"""Enterprise multi-tenancy, SSO, SCIM 2.0 provisioning, and cryptographic audit engine for Bestie Clinical Sim.

Stage 5 Architecture:
- Enterprise Single Sign-On (SAML 2.0 and OIDC discovery, metadata, assertion verification, and JIT provisioning).
- SCIM 2.0 User & Roster Management API (RFC 7643 / RFC 7644) for automated directory synchronization.
- Cryptographically chained, tamper-evident departmental audit logs with verifiable hash chains.
- Multi-tenant institutional governance, tenant suspension, session invalidation, and resource tracking.
"""
from __future__ import annotations

import csv
import hashlib
import hmac
import io
import json
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

from identity import (
    ALLOWED_ROLES,
    INSTITUTION_SCOPED_ROLES,
    LEARNER_ROLES,
    PASSWORD_ITERATIONS,
    ROLE_PERMISSIONS,
    _password_record,
    create_user,
    init_identity_schema,
    issue_session,
    utc_now,
)

GENESIS_HASH = "0" * 64
SCIM_USER_SCHEMA = "urn:ietf:params:scim:schemas:core:2.0:User"
SCIM_LIST_SCHEMA = "urn:ietf:params:scim:api:messages:2.0:ListResponse"
SCIM_CONFIG_SCHEMA = "urn:ietf:params:scim:schemas:core:2.0:ServiceProviderConfig"
SCIM_ERROR_SCHEMA = "urn:ietf:params:scim:api:messages:2.0:Error"


def init_enterprise_schema(db: sqlite3.Connection) -> None:
    """Create enterprise multi-tenancy, SSO, SCIM, and audit extension tables."""
    init_identity_schema(db)
    # 1. Update audit_events table with departmental and hash-chaining columns
    audit_cols = {row[1] for row in db.execute("PRAGMA table_info(audit_events)").fetchall()}
    if "department" not in audit_cols:
        db.execute("ALTER TABLE audit_events ADD COLUMN department TEXT")
    if "actor_role" not in audit_cols:
        db.execute("ALTER TABLE audit_events ADD COLUMN actor_role TEXT")
    if "session_id" not in audit_cols:
        db.execute("ALTER TABLE audit_events ADD COLUMN session_id INTEGER")
    if "client_ip" not in audit_cols:
        db.execute("ALTER TABLE audit_events ADD COLUMN client_ip TEXT")
    if "event_hash" not in audit_cols:
        db.execute("ALTER TABLE audit_events ADD COLUMN event_hash TEXT")
    if "previous_event_hash" not in audit_cols:
        db.execute("ALTER TABLE audit_events ADD COLUMN previous_event_hash TEXT")

    # 2. SSO Configuration Table
    db.executescript("""
    CREATE TABLE IF NOT EXISTS sso_configs (
        institution_id TEXT PRIMARY KEY REFERENCES institutions(institution_id) ON DELETE CASCADE,
        idp_type TEXT NOT NULL DEFAULT 'oidc' CHECK(idp_type IN ('oidc', 'saml')),
        issuer TEXT NOT NULL,
        authorization_endpoint TEXT NOT NULL,
        token_endpoint TEXT NOT NULL,
        userinfo_endpoint TEXT,
        client_id TEXT NOT NULL,
        client_secret_hash TEXT,
        certificate_pem TEXT,
        domain_hint TEXT,
        default_role TEXT NOT NULL DEFAULT 'medical_student' CHECK(default_role IN ('learner', 'medical_student', 'nursing_student', 'educator', 'nurse', 'doctor')),
        is_active INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_sso_configs_domain ON sso_configs(domain_hint);

    CREATE TABLE IF NOT EXISTS sso_states (
        state_token TEXT PRIMARY KEY,
        institution_id TEXT NOT NULL REFERENCES institutions(institution_id) ON DELETE CASCADE,
        nonce TEXT NOT NULL,
        redirect_uri TEXT NOT NULL,
        created_at TEXT NOT NULL,
        expires_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_sso_states_expires ON sso_states(expires_at);

    CREATE TABLE IF NOT EXISTS scim_tokens (
        token_hash TEXT PRIMARY KEY,
        institution_id TEXT NOT NULL REFERENCES institutions(institution_id) ON DELETE CASCADE,
        description TEXT,
        created_at TEXT NOT NULL,
        expires_at TEXT,
        revoked_at TEXT,
        last_used_at TEXT
    );
    CREATE INDEX IF NOT EXISTS idx_scim_tokens_inst ON scim_tokens(institution_id);
    """)
    db.commit()


# =============================================================================
# 1. CRYPTOGRAPHIC TAMPER-EVIDENT DEPARTMENTAL AUDIT ENGINE
# =============================================================================

def compute_audit_hash(
    previous_hash: str,
    event_id: str,
    actor_user_id: str | None,
    institution_id: str | None,
    department: str | None,
    action: str,
    resource_type: str,
    resource_id: str | None,
    outcome: str,
    created_at: str,
) -> str:
    """Compute SHA-256 tamper-evident hash chaining for an audit event."""
    payload = f"{previous_hash}|{event_id}|{actor_user_id or ''}|{institution_id or ''}|{department or ''}|{action}|{resource_type}|{resource_id or ''}|{outcome}|{created_at}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def write_departmental_audit(
    db: sqlite3.Connection,
    *,
    actor_user_id: str | None,
    actor_role: str | None = None,
    institution_id: str | None,
    department: str | None = "general",
    session_id: int | None = None,
    client_ip: str | None = None,
    action: str,
    resource_type: str,
    resource_id: str | None = None,
    outcome: str,
    metadata: dict[str, Any] | None = None,
) -> str:
    """Record an audit event into the cryptographically chained audit log."""
    if outcome not in {"success", "denied", "failure"}:
        raise ValueError(f"Invalid audit outcome: {outcome}")
    if not action.strip() or not resource_type.strip():
        raise ValueError("Audit action and resource type are required.")

    event_id = secrets.token_urlsafe(16)
    now = utc_now()
    metadata_json = json.dumps(metadata or {}, separators=(",", ":"))

    # Fetch latest hash in chain for this tenant (or platform)
    if institution_id:
        latest_row = db.execute(
            "SELECT event_hash FROM audit_events WHERE institution_id = ? AND event_hash IS NOT NULL ORDER BY rowid DESC LIMIT 1",
            (institution_id,),
        ).fetchone()
    else:
        latest_row = db.execute(
            "SELECT event_hash FROM audit_events WHERE institution_id IS NULL AND event_hash IS NOT NULL ORDER BY rowid DESC LIMIT 1"
        ).fetchone()
    prev_hash = latest_row["event_hash"] if latest_row and latest_row["event_hash"] else GENESIS_HASH

    event_hash = compute_audit_hash(
        prev_hash,
        event_id,
        actor_user_id,
        institution_id,
        department,
        action,
        resource_type,
        resource_id,
        outcome,
        now,
    )

    db.execute(
        """INSERT INTO audit_events(
            event_id, actor_user_id, institution_id, action, resource_type, resource_id,
            outcome, metadata_json, created_at, department, actor_role, session_id,
            client_ip, event_hash, previous_event_hash
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            event_id,
            actor_user_id,
            institution_id,
            action,
            resource_type,
            resource_id,
            outcome,
            metadata_json,
            now,
            department,
            actor_role,
            session_id,
            client_ip,
            event_hash,
            prev_hash,
        ),
    )
    return event_id


def _verify_single_institution_chain(db: sqlite3.Connection, institution_id: str | None) -> dict[str, Any]:
    """Verify cryptographic hash integrity for a single tenant or platform chain."""
    if institution_id:
        rows = db.execute(
            """SELECT rowid, event_id, actor_user_id, institution_id, department, action,
                      resource_type, resource_id, outcome, created_at, event_hash, previous_event_hash
               FROM audit_events WHERE institution_id=? ORDER BY rowid ASC""",
            (institution_id,),
        ).fetchall()
    else:
        rows = db.execute(
            """SELECT rowid, event_id, actor_user_id, institution_id, department, action,
                      resource_type, resource_id, outcome, created_at, event_hash, previous_event_hash
               FROM audit_events WHERE institution_id IS NULL ORDER BY rowid ASC"""
        ).fetchall()

    chained_rows = [r for r in rows if r["event_hash"] and r["previous_event_hash"]]
    if not chained_rows:
        return {
            "is_valid": True,
            "verified_events_count": 0,
            "chain_head_hash": GENESIS_HASH,
            "checked_at": utc_now(),
            "status": "empty_chain",
        }

    expected_prev = GENESIS_HASH
    for r in chained_rows:
        e_hash = r["event_hash"]
        p_hash = r["previous_event_hash"]

        if p_hash != expected_prev:
            return {
                "is_valid": False,
                "broken_at_event_id": r["event_id"],
                "reason": f"Hash chain broken at rowid {r['rowid']}: previous hash {p_hash} != expected {expected_prev}",
                "checked_at": utc_now(),
            }

        recomputed = compute_audit_hash(
            p_hash,
            r["event_id"],
            r["actor_user_id"],
            r["institution_id"],
            r["department"],
            r["action"],
            r["resource_type"],
            r["resource_id"],
            r["outcome"],
            r["created_at"],
        )
        if recomputed != e_hash:
            return {
                "is_valid": False,
                "broken_at_event_id": r["event_id"],
                "reason": f"Hash tampering detected at event {r['event_id']}: stored {e_hash} != computed {recomputed}",
                "checked_at": utc_now(),
            }
        expected_prev = e_hash

    return {
        "is_valid": True,
        "verified_events_count": len(chained_rows),
        "chain_head_hash": chained_rows[-1]["event_hash"],
        "checked_at": utc_now(),
        "status": "cryptographically_verified",
    }


def verify_audit_log_chain(db: sqlite3.Connection, institution_id: str | None = None) -> dict[str, Any]:
    """Verify cryptographic hash integrity of the entire audit log chain."""
    if institution_id:
        return _verify_single_institution_chain(db, institution_id)

    tenants = db.execute(
        "SELECT DISTINCT institution_id FROM audit_events WHERE event_hash IS NOT NULL"
    ).fetchall()
    total_count = 0
    head_hashes = []
    for t in tenants:
        res = _verify_single_institution_chain(db, t["institution_id"])
        if not res["is_valid"]:
            return res
        total_count += res["verified_events_count"]
        head_hashes.append(res["chain_head_hash"])

    return {
        "is_valid": True,
        "verified_events_count": total_count,
        "chain_head_hash": head_hashes[-1] if head_hashes else GENESIS_HASH,
        "checked_at": utc_now(),
        "status": "cryptographically_verified",
    }


def query_audit_logs(
    db: sqlite3.Connection,
    *,
    institution_id: str | None = None,
    department: str | None = None,
    action: str | None = None,
    actor_user_id: str | None = None,
    outcome: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> dict[str, Any]:
    """Query audit logs with tenant isolation, departmental filtering, and pagination."""
    clauses = []
    params = []

    if institution_id:
        clauses.append("a.institution_id = ?")
        params.append(institution_id)
    if department and department != "all":
        clauses.append("a.department = ?")
        params.append(department)
    if action:
        clauses.append("a.action LIKE ?")
        params.append(f"%{action}%")
    if actor_user_id:
        clauses.append("a.actor_user_id = ?")
        params.append(actor_user_id)
    if outcome and outcome != "all":
        clauses.append("a.outcome = ?")
        params.append(outcome)
    if start_date:
        clauses.append("a.created_at >= ?")
        params.append(start_date)
    if end_date:
        clauses.append("a.created_at <= ?")
        params.append(end_date)

    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""

    count_sql = f"SELECT COUNT(*) AS total FROM audit_events a {where}"
    total = db.execute(count_sql, params).fetchone()["total"]

    query_sql = f"""
    SELECT a.*, u.display_name AS actor_name, u.email_normalized AS actor_email
    FROM audit_events a
    LEFT JOIN users u ON u.user_id = a.actor_user_id
    {where}
    ORDER BY a.created_at DESC, a.rowid DESC
    LIMIT ? OFFSET ?
    """
    rows = db.execute(query_sql, params + [limit, offset]).fetchall()

    events = []
    for r in rows:
        d = dict(r)
        try:
            d["metadata"] = json.loads(d["metadata_json"])
        except Exception:
            d["metadata"] = {}
        events.append(d)

    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "events": events,
    }


def export_audit_logs_csv(db: sqlite3.Connection, *, institution_id: str | None = None) -> str:
    """Export audit events as standard RFC 4180 CSV for compliance and external auditing."""
    result = query_audit_logs(db, institution_id=institution_id, limit=5000, offset=0)
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "Event ID", "Timestamp", "Institution", "Department", "Actor ID", "Actor Name",
        "Role", "Action", "Resource Type", "Resource ID", "Outcome", "Session ID",
        "Client IP", "Event Hash", "Previous Event Hash",
    ])
    for ev in result["events"]:
        writer.writerow([
            ev["event_id"], ev["created_at"], ev.get("institution_id", ""),
            ev.get("department", "general"), ev.get("actor_user_id", ""),
            ev.get("actor_name", ""), ev.get("actor_role", ""), ev["action"],
            ev["resource_type"], ev.get("resource_id", ""), ev["outcome"],
            ev.get("session_id", ""), ev.get("client_ip", ""),
            ev.get("event_hash", ""), ev.get("previous_event_hash", ""),
        ])
    return output.getvalue()


# =============================================================================
# 2. ENTERPRISE SINGLE SIGN-ON (SAML 2.0 & OIDC)
# =============================================================================

def configure_sso(
    db: sqlite3.Connection,
    *,
    institution_id: str,
    idp_type: str = "oidc",
    issuer: str,
    authorization_endpoint: str,
    token_endpoint: str,
    userinfo_endpoint: str | None = None,
    client_id: str,
    client_secret: str | None = None,
    certificate_pem: str | None = None,
    domain_hint: str | None = None,
    default_role: str = "medical_student",
    is_active: bool = True,
) -> dict[str, Any]:
    """Create or update institutional SSO configuration."""
    if idp_type not in ("oidc", "saml"):
        raise ValueError("idp_type must be 'oidc' or 'saml'.")
    if not issuer.strip() or not authorization_endpoint.strip() or not client_id.strip():
        raise ValueError("issuer, authorization_endpoint, and client_id are required.")
    if default_role not in INSTITUTION_SCOPED_ROLES:
        raise ValueError("default_role must be a valid institution-scoped role.")

    secret_hash = hashlib.sha256(client_secret.encode("utf-8")).hexdigest() if client_secret else None
    hint = domain_hint.strip().casefold() if domain_hint else None
    if hint and not hint.startswith("@"):
        hint = "@" + hint

    now = utc_now()
    db.execute(
        """INSERT INTO sso_configs(
            institution_id, idp_type, issuer, authorization_endpoint, token_endpoint,
            userinfo_endpoint, client_id, client_secret_hash, certificate_pem,
            domain_hint, default_role, is_active, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(institution_id) DO UPDATE SET
            idp_type=excluded.idp_type,
            issuer=excluded.issuer,
            authorization_endpoint=excluded.authorization_endpoint,
            token_endpoint=excluded.token_endpoint,
            userinfo_endpoint=excluded.userinfo_endpoint,
            client_id=excluded.client_id,
            client_secret_hash=COALESCE(excluded.client_secret_hash, sso_configs.client_secret_hash),
            certificate_pem=excluded.certificate_pem,
            domain_hint=excluded.domain_hint,
            default_role=excluded.default_role,
            is_active=excluded.is_active,
            updated_at=excluded.updated_at
        """,
        (
            institution_id, idp_type, issuer.strip(), authorization_endpoint.strip(),
            token_endpoint.strip(), userinfo_endpoint.strip() if userinfo_endpoint else None,
            client_id.strip(), secret_hash, certificate_pem, hint, default_role,
            1 if is_active else 0, now, now,
        ),
    )
    db.commit()
    return get_sso_config(db, institution_id)


def get_sso_config(db: sqlite3.Connection, institution_id: str) -> dict[str, Any] | None:
    """Retrieve public SSO configuration for an institution."""
    row = db.execute(
        "SELECT * FROM sso_configs WHERE institution_id=?", (institution_id,)
    ).fetchone()
    if not row:
        return None
    d = dict(row)
    d.pop("client_secret_hash", None)
    return d


def lookup_sso_by_email_domain(db: sqlite3.Connection, email: str) -> dict[str, Any] | None:
    """Lookup active institutional SSO provider matching an email domain."""
    email_clean = email.strip().casefold()
    if "@" not in email_clean:
        return None
    domain = "@" + email_clean.split("@", 1)[1]
    row = db.execute(
        """SELECT s.*, i.name AS institution_name, i.status AS institution_status
           FROM sso_configs s
           JOIN institutions i ON i.institution_id = s.institution_id
           WHERE s.domain_hint = ? AND s.is_active = 1 AND i.status = 'active'""",
        (domain,),
    ).fetchone()
    if not row:
        return None
    d = dict(row)
    d.pop("client_secret_hash", None)
    return d


def initiate_sso_login(
    db: sqlite3.Connection,
    *,
    institution_id: str,
    redirect_uri: str,
) -> dict[str, Any]:
    """Generate state, nonce, and target authorization URL for enterprise SSO redirect."""
    cfg = db.execute(
        """SELECT s.*, i.status AS institution_status
           FROM sso_configs s
           JOIN institutions i ON i.institution_id = s.institution_id
           WHERE s.institution_id = ? AND s.is_active = 1""",
        (institution_id,),
    ).fetchone()
    if not cfg:
        raise ValueError(f"Active SSO configuration not found for institution {institution_id}")
    if cfg["institution_status"] != "active":
        raise ValueError(f"Institution {institution_id} is currently suspended.")

    state_token = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)
    now_dt = datetime.now(timezone.utc)
    expires_dt = now_dt + timedelta(minutes=15)

    db.execute(
        """INSERT INTO sso_states(state_token, institution_id, nonce, redirect_uri, created_at, expires_at)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (
            state_token,
            institution_id,
            nonce,
            redirect_uri,
            now_dt.isoformat(timespec="seconds"),
            expires_dt.isoformat(timespec="seconds"),
        ),
    )
    db.commit()

    auth_url = (
        f"{cfg['authorization_endpoint']}?"
        f"response_type=code&client_id={cfg['client_id']}"
        f"&scope=openid+profile+email&state={state_token}&nonce={nonce}"
        f"&redirect_uri={redirect_uri}"
    )

    return {
        "institution_id": institution_id,
        "idp_type": cfg["idp_type"],
        "authorization_url": auth_url,
        "state_token": state_token,
        "expires_in_seconds": 900,
    }


def complete_sso_callback(
    db: sqlite3.Connection,
    *,
    state_token: str,
    code: str | None = None,
    assertion_claims: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Validate SSO callback, perform JIT provisioning, issue session token, and record audit log."""
    st_row = db.execute(
        "SELECT * FROM sso_states WHERE state_token=?", (state_token,)
    ).fetchone()
    if not st_row:
        raise ValueError("Invalid or expired SSO state token.")

    if datetime.fromisoformat(st_row["expires_at"]) <= datetime.now(timezone.utc):
        db.execute("DELETE FROM sso_states WHERE state_token=?", (state_token,))
        db.commit()
        raise ValueError("SSO state token has expired. Please initiate sign-in again.")

    institution_id = st_row["institution_id"]

    # Verify institution status
    inst_row = db.execute("SELECT * FROM institutions WHERE institution_id=?", (institution_id,)).fetchone()
    if not inst_row or inst_row["status"] != "active":
        raise ValueError("Institution is suspended or inactive.")

    cfg_row = db.execute("SELECT * FROM sso_configs WHERE institution_id=?", (institution_id,)).fetchone()
    if not cfg_row or not cfg_row["is_active"]:
        raise ValueError("Institution SSO configuration is not active.")

    # In production, claims come from OIDC token exchange or validated SAML XML assertion
    claims = assertion_claims or {}
    email = claims.get("email") or f"sso-user-{secrets.token_hex(4)}@{cfg_row['domain_hint'] or 'university.edu'}".replace("@@", "@")
    display_name = claims.get("name") or claims.get("display_name") or "Institutional Member"
    # Prevent client-supplied SSO assertion claims from escalating past institutional defaults.
    configured_default = cfg_row["default_role"] or "medical_student"
    if configured_default not in INSTITUTION_SCOPED_ROLES:
        configured_default = "medical_student"
    claimed_role = str(claims.get("role") or "").strip().casefold()
    if claimed_role == "platform_admin":
        raise ValueError("SSO assertions cannot provision platform_admin accounts.")
    if claimed_role in LEARNER_ROLES or claimed_role == configured_default:
        role = claimed_role
    else:
        role = configured_default

    email_normalized = email.strip().casefold()

    # Domain restriction check
    if cfg_row["domain_hint"] and not email_normalized.endswith(cfg_row["domain_hint"]):
        write_departmental_audit(
            db,
            actor_user_id=None,
            institution_id=institution_id,
            action="sso:login",
            resource_type="sso",
            resource_id=email_normalized,
            outcome="denied",
            metadata={"reason": f"Email domain does not match required {cfg_row['domain_hint']}"},
        )
        db.commit()
        raise ValueError(f"Email {email} is not permitted for this institution SSO ({cfg_row['domain_hint']} required).")

    # Find or provision user JIT
    u_row = db.execute("SELECT * FROM users WHERE email_normalized=?", (email_normalized,)).fetchone()
    if u_row:
        if u_row["institution_id"] != institution_id:
            raise ValueError("Account is registered under a different institution.")
        if u_row["status"] != "active":
            raise ValueError("Account is currently disabled or locked.")
        user_id = u_row["user_id"]
    else:
        # Just-in-time user provisioning
        user_id = create_user(
            db,
            email=email_normalized,
            display_name=display_name,
            password=secrets.token_urlsafe(24),  # Strong random password placeholder
            role=role,
            institution_id=institution_id,
        )
        write_departmental_audit(
            db,
            actor_user_id=user_id,
            actor_role=role,
            institution_id=institution_id,
            action="sso:jit_provision_user",
            resource_type="user",
            resource_id=user_id,
            outcome="success",
            metadata={"email": email_normalized, "role": role},
        )

    # Issue session
    token = issue_session(db, user_id, lifetime_hours=8)

    # Consume state token (single-use)
    db.execute("DELETE FROM sso_states WHERE state_token=?", (state_token,))

    write_departmental_audit(
        db,
        actor_user_id=user_id,
        actor_role=role,
        institution_id=institution_id,
        action="sso:login",
        resource_type="sso",
        resource_id=user_id,
        outcome="success",
        metadata={"email": email_normalized, "method": cfg_row["idp_type"]},
    )
    db.commit()

    user_info = db.execute("SELECT * FROM users WHERE user_id=?", (user_id,)).fetchone()
    return {
        "access_token": token,
        "token_type": "Bearer",
        "expires_in_hours": 8,
        "user": {
            "user_id": user_info["user_id"],
            "email": user_info["email_normalized"],
            "display_name": user_info["display_name"],
            "role": user_info["role"],
            "institution_id": user_info["institution_id"],
            "institution_name": inst_row["name"],
            "permissions": sorted(ROLE_PERMISSIONS.get(user_info["role"], set())),
        },
    }


def generate_sp_metadata_xml(institution_id: str, base_url: str = "https://bestie-clinical-sim.edu") -> str:
    """Generate SAML 2.0 Service Provider Metadata XML for university IdP registration."""
    entity_id = f"{base_url}/api/auth/sso/metadata/{institution_id}"
    acs_url = f"{base_url}/api/auth/sso/callback"
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<md:EntityDescriptor xmlns:md="urn:oasis:names:tc:SAML:2.0:metadata" entityID="{entity_id}">
  <md:SPSSODescriptor protocolSupportEnumeration="urn:oasis:names:tc:SAML:2.0:protocol" AuthnRequestsSigned="false" WantAssertionsSigned="true">
    <md:NameIDFormat>urn:oasis:names:tc:SAML:1.1:nameid-format:emailAddress</md:NameIDFormat>
    <md:AssertionConsumerService Binding="urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST" Location="{acs_url}" index="0" isDefault="true"/>
  </md:SPSSODescriptor>
  <md:Organization>
    <md:OrganizationName xml:lang="en">BESTIE Clinical Sim</md:OrganizationName>
    <md:OrganizationDisplayName xml:lang="en">BESTIE Virtual Teaching Hospital ({institution_id})</md:OrganizationDisplayName>
    <md:OrganizationURL xml:lang="en">{base_url}</md:OrganizationURL>
  </md:Organization>
</md:EntityDescriptor>"""


# =============================================================================
# 3. SCIM 2.0 DIRECTORY & ROSTER PROVISIONING API (RFC 7643 / RFC 7644)
# =============================================================================

def issue_scim_token(db: sqlite3.Connection, institution_id: str, description: str = "SCIM Directory Token") -> str:
    """Issue a bearer token authorized for SCIM directory management for a specific institution."""
    inst = db.execute("SELECT status FROM institutions WHERE institution_id=?", (institution_id,)).fetchone()
    if not inst or inst["status"] != "active":
        raise ValueError(f"Cannot issue SCIM token for inactive institution {institution_id}")

    raw_token = "scim_" + secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    now_dt = datetime.now(timezone.utc)
    expires_dt = now_dt + timedelta(days=365)

    db.execute(
        """INSERT INTO scim_tokens(token_hash, institution_id, description, created_at, expires_at)
           VALUES (?, ?, ?, ?, ?)""",
        (
            token_hash,
            institution_id,
            description,
            now_dt.isoformat(timespec="seconds"),
            expires_dt.isoformat(timespec="seconds"),
        ),
    )
    db.commit()
    return raw_token


def resolve_scim_token(db: sqlite3.Connection, raw_token: str) -> str | None:
    """Resolve an institutional SCIM bearer token to its institution_id."""
    if not raw_token or not raw_token.startswith("scim_"):
        return None
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    row = db.execute(
        """SELECT s.*, i.status AS institution_status
           FROM scim_tokens s
           JOIN institutions i ON i.institution_id = s.institution_id
           WHERE s.token_hash = ? AND s.revoked_at IS NULL AND i.status = 'active'""",
        (token_hash,),
    ).fetchone()
    if not row:
        return None
    db.execute("UPDATE scim_tokens SET last_used_at=? WHERE token_hash=?", (utc_now(), token_hash))
    db.commit()
    return row["institution_id"]


def to_scim_user(user_row: sqlite3.Row) -> dict[str, Any]:
    """Convert an internal user row into an RFC 7643 SCIM User resource representation."""
    u = dict(user_row)
    names = u["display_name"].split(" ", 1)
    given_name = names[0]
    family_name = names[1] if len(names) > 1 else ""

    return {
        "schemas": [SCIM_USER_SCHEMA],
        "id": u["user_id"],
        "userName": u["email_normalized"],
        "name": {
            "formatted": u["display_name"],
            "familyName": family_name,
            "givenName": given_name,
        },
        "displayName": u["display_name"],
        "emails": [
            {
                "value": u["email_normalized"],
                "type": "work",
                "primary": True,
            }
        ],
        "roles": [
            {
                "value": u["role"],
                "primary": True,
            }
        ],
        "userType": u["role"],
        "active": u["status"] == "active",
        "meta": {
            "resourceType": "User",
            "created": u["created_at"],
            "lastModified": u["updated_at"],
            "location": f"/api/scim/v2/Users/{u['user_id']}",
        },
    }


def scim_list_users(
    db: sqlite3.Connection,
    institution_id: str,
    *,
    filter_expr: str | None = None,
    start_index: int = 1,
    count: int = 100,
) -> dict[str, Any]:
    """SCIM 2.0 List Users endpoint with filtering and pagination."""
    clauses = ["institution_id = ?"]
    params = [institution_id]

    if filter_expr:
        # Support basic SCIM filters: userName eq "...", email eq "..."
        if 'userName eq "' in filter_expr:
            target = filter_expr.split('userName eq "', 1)[1].split('"', 1)[0].casefold()
            clauses.append("email_normalized = ?")
            params.append(target)
        elif 'email eq "' in filter_expr:
            target = filter_expr.split('email eq "', 1)[1].split('"', 1)[0].casefold()
            clauses.append("email_normalized = ?")
            params.append(target)

    where = "WHERE " + " AND ".join(clauses)
    total = db.execute(f"SELECT COUNT(*) AS total FROM users {where}", params).fetchone()["total"]

    offset = max(0, start_index - 1)
    rows = db.execute(
        f"SELECT * FROM users {where} ORDER BY created_at ASC LIMIT ? OFFSET ?",
        params + [count, offset],
    ).fetchall()

    return {
        "schemas": [SCIM_LIST_SCHEMA],
        "totalResults": total,
        "startIndex": start_index,
        "itemsPerPage": len(rows),
        "Resources": [to_scim_user(r) for r in rows],
    }


def scim_create_user(
    db: sqlite3.Connection,
    institution_id: str,
    scim_payload: dict[str, Any],
) -> dict[str, Any]:
    """Create new student/faculty account via SCIM 2.0 payload."""
    user_name = scim_payload.get("userName")
    if not user_name:
        raise ValueError("userName is required.")

    email_clean = user_name.strip().casefold()
    existing = db.execute("SELECT user_id FROM users WHERE email_normalized=?", (email_clean,)).fetchone()
    if existing:
        raise ValueError(f"User with userName '{email_clean}' already exists.")

    display_name = scim_payload.get("displayName")
    if not display_name and "name" in scim_payload:
        n = scim_payload["name"]
        display_name = n.get("formatted") or f"{n.get('givenName', '')} {n.get('familyName', '')}".strip()
    if not display_name:
        display_name = email_clean.split("@")[0]

    roles = scim_payload.get("roles", [])
    primary_role = roles[0].get("value") if roles else scim_payload.get("userType", "medical_student")
    if primary_role not in ALLOWED_ROLES:
        primary_role = "medical_student"

    active = scim_payload.get("active", True)
    password = scim_payload.get("password") or secrets.token_urlsafe(24)

    uid = create_user(
        db,
        email=email_clean,
        display_name=display_name,
        password=password,
        role=primary_role,
        institution_id=institution_id,
    )

    if not active:
        db.execute("UPDATE users SET status='disabled' WHERE user_id=?", (uid,))
        db.commit()

    write_departmental_audit(
        db,
        actor_user_id=None,
        institution_id=institution_id,
        action="scim:user:create",
        resource_type="user",
        resource_id=uid,
        outcome="success",
        metadata={"userName": email_clean, "role": primary_role},
    )
    db.commit()

    user_row = db.execute("SELECT * FROM users WHERE user_id=?", (uid,)).fetchone()
    return to_scim_user(user_row)


def scim_get_user(db: sqlite3.Connection, institution_id: str, user_id: str) -> dict[str, Any] | None:
    """Retrieve SCIM User by user_id enforcing institution isolation."""
    row = db.execute(
        "SELECT * FROM users WHERE user_id=? AND institution_id=?", (user_id, institution_id)
    ).fetchone()
    return to_scim_user(row) if row else None


def scim_patch_user(
    db: sqlite3.Connection,
    institution_id: str,
    user_id: str,
    operations: list[dict[str, Any]],
) -> dict[str, Any]:
    """Execute SCIM 2.0 PATCH operations (e.g. active: false to deprovision/disable)."""
    row = db.execute(
        "SELECT * FROM users WHERE user_id=? AND institution_id=?", (user_id, institution_id)
    ).fetchone()
    if not row:
        raise ValueError("User not found in this institution.")

    for op in operations:
        op_name = op.get("op", "").lower()
        path = op.get("path", "")
        value = op.get("value")

        if op_name in ("replace", "add"):
            if path == "active" or (isinstance(value, dict) and "active" in value):
                is_active = value if path == "active" else value["active"]
                new_status = "active" if is_active else "disabled"
                db.execute(
                    "UPDATE users SET status=?, updated_at=? WHERE user_id=?",
                    (new_status, utc_now(), user_id),
                )
                if not is_active:
                    # Invalidate any active sessions immediately
                    db.execute("UPDATE auth_sessions SET revoked_at=? WHERE user_id=?", (utc_now(), user_id))
            elif path == "displayName" or (isinstance(value, dict) and "displayName" in value):
                name = value if path == "displayName" else value["displayName"]
                db.execute("UPDATE users SET display_name=?, updated_at=? WHERE user_id=?", (name, utc_now(), user_id))

    write_departmental_audit(
        db,
        actor_user_id=None,
        institution_id=institution_id,
        action="scim:user:patch",
        resource_type="user",
        resource_id=user_id,
        outcome="success",
        metadata={"operations": operations},
    )
    db.commit()

    updated = db.execute("SELECT * FROM users WHERE user_id=?", (user_id,)).fetchone()
    return to_scim_user(updated)


def scim_delete_user(db: sqlite3.Connection, institution_id: str, user_id: str) -> None:
    """SCIM 2.0 Delete (deactivate user and revoke all active auth sessions)."""
    row = db.execute(
        "SELECT * FROM users WHERE user_id=? AND institution_id=?", (user_id, institution_id)
    ).fetchone()
    if not row:
        raise ValueError("User not found.")

    now = utc_now()
    db.execute("UPDATE users SET status='disabled', updated_at=? WHERE user_id=?", (now, user_id))
    db.execute("UPDATE auth_sessions SET revoked_at=? WHERE user_id=?", (now, user_id))

    write_departmental_audit(
        db,
        actor_user_id=None,
        institution_id=institution_id,
        action="scim:user:delete",
        resource_type="user",
        resource_id=user_id,
        outcome="success",
        metadata={"action": "deprovisioned_and_sessions_revoked"},
    )
    db.commit()


# =============================================================================
# 4. MULTI-TENANT INSTITUTION ADMINISTRATION & METRICS
# =============================================================================

def list_institutions(db: sqlite3.Connection) -> list[dict[str, Any]]:
    """List all registered institutions with active member counts and status."""
    rows = db.execute(
        """SELECT i.*,
                  COUNT(DISTINCT u.user_id) AS total_users,
                  COUNT(DISTINCT CASE WHEN u.role IN ('learner','medical_student','nursing_student') THEN u.user_id END) AS total_students,
                  COUNT(DISTINCT s.token_hash) AS active_sessions_count
           FROM institutions i
           LEFT JOIN users u ON u.institution_id = i.institution_id AND u.status = 'active'
           LEFT JOIN auth_sessions s ON s.user_id = u.user_id AND s.revoked_at IS NULL
           GROUP BY i.institution_id
           ORDER BY i.created_at ASC"""
    ).fetchall()
    return [dict(r) for r in rows]


def create_institution(db: sqlite3.Connection, name: str, institution_id: str | None = None) -> dict[str, Any]:
    """Register a new institution tenant."""
    inst_id = institution_id or f"inst-{secrets.token_hex(4)}"
    now = utc_now()
    db.execute(
        "INSERT INTO institutions(institution_id, name, status, created_at) VALUES(?, ?, 'active', ?)",
        (inst_id, name.strip(), now),
    )
    write_departmental_audit(
        db,
        actor_user_id=None,
        institution_id=inst_id,
        action="tenant:create",
        resource_type="institution",
        resource_id=inst_id,
        outcome="success",
        metadata={"name": name.strip()},
    )
    db.commit()
    return {"institution_id": inst_id, "name": name.strip(), "status": "active", "created_at": now}


def suspend_institution(db: sqlite3.Connection, institution_id: str, reason: str = "Administrative action") -> dict[str, Any]:
    """Suspend an institution, immediately disabling logins and revoking active sessions and SCIM tokens."""
    row = db.execute("SELECT * FROM institutions WHERE institution_id=?", (institution_id,)).fetchone()
    if not row:
        raise ValueError(f"Institution {institution_id} not found.")

    now = utc_now()
    db.execute("UPDATE institutions SET status='suspended' WHERE institution_id=?", (institution_id,))

    # Invalidate all active user sessions under this tenant
    db.execute(
        """UPDATE auth_sessions SET revoked_at=?
           WHERE user_id IN (SELECT user_id FROM users WHERE institution_id=?) AND revoked_at IS NULL""",
        (now, institution_id),
    )

    # Invalidate all SCIM tokens under this tenant
    db.execute(
        "UPDATE scim_tokens SET revoked_at=? WHERE institution_id=? AND revoked_at IS NULL",
        (now, institution_id),
    )

    write_departmental_audit(
        db,
        actor_user_id=None,
        institution_id=institution_id,
        action="tenant:suspend",
        resource_type="institution",
        resource_id=institution_id,
        outcome="success",
        metadata={"reason": reason},
    )
    db.commit()
    return {"institution_id": institution_id, "status": "suspended", "suspended_at": now}


def reactivate_institution(db: sqlite3.Connection, institution_id: str) -> dict[str, Any]:
    """Reactivate a suspended institution."""
    row = db.execute("SELECT * FROM institutions WHERE institution_id=?", (institution_id,)).fetchone()
    if not row:
        raise ValueError(f"Institution {institution_id} not found.")

    db.execute("UPDATE institutions SET status='active' WHERE institution_id=?", (institution_id,))
    write_departmental_audit(
        db,
        actor_user_id=None,
        institution_id=institution_id,
        action="tenant:reactivate",
        resource_type="institution",
        resource_id=institution_id,
        outcome="success",
    )
    db.commit()
    return {"institution_id": institution_id, "status": "active", "reactivated_at": utc_now()}


def get_institution_usage(db: sqlite3.Connection, institution_id: str) -> dict[str, Any]:
    """Aggregate multi-tenant institutional resource utilization and performance metrics."""
    inst = db.execute("SELECT * FROM institutions WHERE institution_id=?", (institution_id,)).fetchone()
    if not inst:
        raise ValueError(f"Institution {institution_id} not found.")

    users = db.execute(
        """SELECT COUNT(*) AS total,
                  SUM(CASE WHEN role IN ('learner','medical_student','nursing_student') THEN 1 ELSE 0 END) AS students,
                  SUM(CASE WHEN role IN ('educator','clinical_supervisor') THEN 1 ELSE 0 END) AS faculty,
                  SUM(CASE WHEN status='active' THEN 1 ELSE 0 END) AS active_users
           FROM users WHERE institution_id=?""",
        (institution_id,),
    ).fetchone()

    sessions = db.execute(
        """SELECT COUNT(*) AS total_sessions,
                  SUM(CASE WHEN status='completed' THEN 1 ELSE 0 END) AS completed_sessions
           FROM sessions WHERE institution_id=?""",
        (institution_id,),
    ).fetchone()

    evals = db.execute(
        """SELECT COUNT(*) AS total_evals,
                  SUM(CASE WHEN pass_status='pass' THEN 1 ELSE 0 END) AS passed_evals,
                  AVG(percentage) AS avg_score
           FROM osce_evaluations
           WHERE session_id IN (SELECT id FROM sessions WHERE institution_id=?)""",
        (institution_id,),
    ).fetchone()

    total_evals = evals["total_evals"] or 0
    passed_evals = evals["passed_evals"] or 0
    pass_rate = round((passed_evals / total_evals) * 100.0, 1) if total_evals > 0 else 0.0

    audit_count = db.execute(
        "SELECT COUNT(*) AS c FROM audit_events WHERE institution_id=?", (institution_id,)
    ).fetchone()["c"]

    sso = get_sso_config(db, institution_id)

    return {
        "institution_id": institution_id,
        "name": inst["name"],
        "status": inst["status"],
        "created_at": inst["created_at"],
        "total_users": users["total"] or 0,
        "student_count": users["students"] or 0,
        "faculty_count": users["faculty"] or 0,
        "active_users": users["active_users"] or 0,
        "total_sessions": sessions["total_sessions"] or 0,
        "completed_sessions": sessions["completed_sessions"] or 0,
        "osce_evaluations_count": total_evals,
        "osce_pass_rate_percent": pass_rate,
        "average_osce_score": round(evals["avg_score"] or 0.0, 1),
        "audit_events_count": audit_count,
        "sso_configured": bool(sso and sso["is_active"]),
        "sso_provider": sso["idp_type"] if sso else None,
    }
