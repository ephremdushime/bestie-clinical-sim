"""FastAPI router exposing Enterprise SSO, SCIM 2.0, Departmental Audit, and Multi-Tenancy endpoints.
"""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Header, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from enterprise import (
    SCIM_CONFIG_SCHEMA,
    SCIM_ERROR_SCHEMA,
    SCIM_LIST_SCHEMA,
    SCIM_USER_SCHEMA,
    SSO_VERIFIED_FEDERATION_ENABLED,
    complete_sso_callback,
    configure_sso,
    create_institution,
    ensure_enterprise_schema,
    export_audit_logs_csv,
    generate_sp_metadata_xml,
    get_institution_usage,
    get_sso_config,
    init_enterprise_schema,
    initiate_sso_login,
    issue_scim_token,
    list_institutions,
    lookup_sso_by_email_domain,
    query_audit_logs,
    reactivate_institution,
    resolve_scim_token,
    scim_create_user,
    scim_delete_user,
    scim_get_user,
    scim_list_users,
    scim_patch_user,
    suspend_institution,
    update_institution_onboarding,
    verify_audit_log_chain,
    write_departmental_audit,
)
from identity import (
    ALLOWED_ROLES,
    INSTITUTION_SCOPED_ROLES,
    create_institution_invitation,
    create_user,
    has_permission,
    init_identity_schema,
    issue_password_reset_token,
    list_users_for_admin,
    resolve_session,
    update_user_by_admin,
    write_audit_event,
)

ROOT = Path(__file__).resolve().parent
DB_PATH = Path(os.getenv("CLINICAL_SIM_DB", str(ROOT / "clinical_sim.db")))

router = APIRouter(tags=["enterprise"])


def _db() -> sqlite3.Connection:
    ensure_enterprise_schema(DB_PATH)
    db = sqlite3.connect(DB_PATH, timeout=20)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db


def _get_current_user(request: Request, db: sqlite3.Connection) -> sqlite3.Row | None:
    token = request.headers.get("Authorization", "").replace("Bearer ", "").strip()
    if not token:
        return None
    return resolve_session(db, token)


def _require_admin(request: Request, db: sqlite3.Connection, allow_institution_admin: bool = True) -> Any:
    user = _get_current_user(request, db)
    if not user:
        raise HTTPException(401, "Invalid, missing, expired, or revoked authentication session.")

    if has_permission(user, "institution:manage"):
        return user
    if allow_institution_admin and has_permission(
        user, "user:manage_institution", institution_id=user["institution_id"]
    ):
        return user
    raise HTTPException(403, "Administrator privileges required.")


def _require_scim_institution(request: Request, db: sqlite3.Connection) -> str:
    auth_header = request.headers.get("Authorization", "").strip()
    if not auth_header.startswith("Bearer "):
        raise HTTPException(401, "Bearer token required for SCIM directory access.")
    token = auth_header[7:].strip()
    inst_id = resolve_scim_token(db, token)
    if not inst_id:
        raise HTTPException(401, "Invalid, expired, or revoked SCIM authorization token.")
    return inst_id


# =============================================================================
# 1. ENTERPRISE SINGLE SIGN-ON (SSO) ENDPOINTS
# =============================================================================

@router.get("/api/auth/sso/lookup")
def sso_lookup_endpoint(email: str = Query(..., description="User email for domain-based SSO discovery")):
    """Lookup institutional SSO status; reports unavailable until verified IdP token validation is enabled."""
    db = _db()
    try:
        cfg = lookup_sso_by_email_domain(db, email)
        if not cfg:
            return {
                "sso_enabled": False,
                "sso_available": False,
                "message": "No institutional SSO configured for this email domain.",
            }
        if not SSO_VERIFIED_FEDERATION_ENABLED:
            return {
                "sso_enabled": False,
                "sso_available": False,
                "configured": True,
                "institution_id": cfg["institution_id"],
                "institution_name": cfg["institution_name"],
                "idp_type": cfg["idp_type"],
                "message": "Institutional SSO sign-in is disabled pending verified OIDC/SAML cryptographic validation. Please sign in with your institutional email and password.",
            }
        return {
            "sso_enabled": True,
            "sso_available": True,
            "institution_id": cfg["institution_id"],
            "institution_name": cfg["institution_name"],
            "idp_type": cfg["idp_type"],
            "domain_hint": cfg["domain_hint"],
        }
    finally:
        db.close()


@router.get("/api/auth/sso/config/{institution_id}")
def sso_config_endpoint(institution_id: str):
    """Retrieve public SSO endpoint details for an institution."""
    db = _db()
    try:
        cfg = get_sso_config(db, institution_id)
        if not cfg:
            raise HTTPException(404, f"SSO is not configured for institution {institution_id}")
        cfg["sso_available"] = SSO_VERIFIED_FEDERATION_ENABLED
        return cfg
    finally:
        db.close()


class SsoInitiateRequest(BaseModel):
    institution_id: str = Field(min_length=1)
    redirect_uri: str = Field(default="https://bestie-clinical-sim.edu/auth/callback")


@router.post("/api/auth/sso/login")
def sso_login_endpoint(body: SsoInitiateRequest):
    """Fail-closed until verified OIDC Authorization Code + PKCE + JWKS validation is implemented."""
    db = _db()
    try:
        return initiate_sso_login(db, institution_id=body.institution_id, redirect_uri=body.redirect_uri)
    except NotImplementedError as e:
        raise HTTPException(501, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))
    finally:
        db.close()


class SsoCallbackRequest(BaseModel):
    state_token: str = Field(min_length=1)
    code: str | None = None


@router.post("/api/auth/sso/callback")
def sso_callback_endpoint(body: SsoCallbackRequest):
    """Fail-closed SSO callback: client-supplied identity claims are forbidden."""
    db = _db()
    try:
        return complete_sso_callback(
            db,
            state_token=body.state_token,
            code=body.code,
            assertion_claims=None,
        )
    except PermissionError as e:
        raise HTTPException(501, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))
    finally:
        db.close()


@router.get("/api/auth/sso/metadata/{institution_id}")
def sso_metadata_endpoint(institution_id: str):
    """Return SAML 2.0 Service Provider Metadata XML for university registration."""
    xml_content = generate_sp_metadata_xml(institution_id)
    return Response(content=xml_content, media_type="application/xml")


class SsoConfigureRequest(BaseModel):
    institution_id: str
    idp_type: str = "oidc"
    issuer: str
    authorization_endpoint: str
    token_endpoint: str
    userinfo_endpoint: str | None = None
    client_id: str
    client_secret: str | None = None
    certificate_pem: str | None = None
    domain_hint: str | None = None
    default_role: str = "medical_student"
    is_active: bool = True


@router.post("/api/admin/sso")
def configure_sso_endpoint(body: SsoConfigureRequest, request: Request):
    """Configure or update institutional SSO connection."""
    db = _db()
    try:
        admin = _require_admin(request, db)
        if admin["role"] != "platform_admin" and admin["institution_id"] != body.institution_id:
            raise HTTPException(403, "Cannot configure SSO for another institution.")
        return configure_sso(
            db,
            institution_id=body.institution_id,
            idp_type=body.idp_type,
            issuer=body.issuer,
            authorization_endpoint=body.authorization_endpoint,
            token_endpoint=body.token_endpoint,
            userinfo_endpoint=body.userinfo_endpoint,
            client_id=body.client_id,
            client_secret=body.client_secret,
            certificate_pem=body.certificate_pem,
            domain_hint=body.domain_hint,
            default_role=body.default_role,
            is_active=body.is_active,
        )
    except ValueError as e:
        raise HTTPException(400, str(e))
    finally:
        db.close()


# =============================================================================
# 2. SCIM 2.0 USER & ROSTER PROVISIONING API (RFC 7643 / RFC 7644)
# =============================================================================

@router.get("/api/scim/v2/ServiceProviderConfig")
def scim_service_provider_config():
    """SCIM 2.0 Service Provider Capabilities Discovery."""
    return {
        "schemas": [SCIM_CONFIG_SCHEMA],
        "patch": {"supported": True},
        "bulk": {"supported": False, "maxOperations": 0, "maxPayloadSize": 0},
        "filter": {"supported": True, "maxResults": 200},
        "changePassword": {"supported": False},
        "sort": {"supported": False},
        "etag": {"supported": False},
        "authenticationSchemes": [
            {
                "name": "OAuth Bearer Token",
                "description": "Authentication using institutional SCIM bearer tokens",
                "specUri": "http://www.rfc-editor.org/info/rfc6750",
                "type": "oauthbearertoken",
                "primary": True,
            }
        ],
        "meta": {
            "resourceType": "ServiceProviderConfig",
            "created": "2026-01-01T00:00:00Z",
            "lastModified": "2026-01-01T00:00:00Z",
            "location": "/api/scim/v2/ServiceProviderConfig",
        },
    }


@router.get("/api/scim/v2/Schemas")
def scim_schemas():
    """SCIM 2.0 Supported Resource Schemas."""
    return {
        "schemas": [SCIM_LIST_SCHEMA],
        "totalResults": 1,
        "itemsPerPage": 1,
        "startIndex": 1,
        "Resources": [
            {
                "id": SCIM_USER_SCHEMA,
                "name": "User",
                "description": "User Account Schema for Medical Students and Faculty",
            }
        ],
    }


@router.get("/api/scim/v2/ResourceTypes")
def scim_resource_types():
    """SCIM 2.0 Resource Types."""
    return {
        "schemas": [SCIM_LIST_SCHEMA],
        "totalResults": 1,
        "itemsPerPage": 1,
        "startIndex": 1,
        "Resources": [
            {
                "id": "User",
                "name": "User",
                "endpoint": "/Users",
                "description": "Medical Simulation User",
                "schema": SCIM_USER_SCHEMA,
            }
        ],
    }


@router.get("/api/scim/v2/Users")
def scim_users_get(
    request: Request,
    filter: str | None = None,
    startIndex: int = 1,
    count: int = 100,
):
    """List users via SCIM 2.0 scoped to authorized institution."""
    db = _db()
    try:
        inst_id = _require_scim_institution(request, db)
        return scim_list_users(db, inst_id, filter_expr=filter, start_index=startIndex, count=count)
    finally:
        db.close()


@router.post("/api/scim/v2/Users", status_code=201)
def scim_users_post(request: Request, payload: dict[str, Any]):
    """Create a new user account via SCIM 2.0 directory provisioning."""
    db = _db()
    try:
        inst_id = _require_scim_institution(request, db)
        return scim_create_user(db, inst_id, payload)
    except ValueError as e:
        status_code = 409 if "already exists" in str(e) else 400
        raise HTTPException(
            status_code=status_code,
            detail={
                "schemas": [SCIM_ERROR_SCHEMA],
                "detail": str(e),
                "status": str(status_code),
            },
        )
    finally:
        db.close()


@router.get("/api/scim/v2/Users/{user_id}")
def scim_user_get(user_id: str, request: Request):
    """Retrieve user details via SCIM 2.0."""
    db = _db()
    try:
        inst_id = _require_scim_institution(request, db)
        u = scim_get_user(db, inst_id, user_id)
        if not u:
            raise HTTPException(404, {"schemas": [SCIM_ERROR_SCHEMA], "detail": "User not found", "status": "404"})
        return u
    finally:
        db.close()


@router.patch("/api/scim/v2/Users/{user_id}")
def scim_user_patch(user_id: str, request: Request, payload: dict[str, Any]):
    """Update user attributes or deprovision via SCIM 2.0 PATCH."""
    db = _db()
    try:
        inst_id = _require_scim_institution(request, db)
        ops = payload.get("Operations", [])
        return scim_patch_user(db, inst_id, user_id, ops)
    except ValueError as e:
        raise HTTPException(400, {"schemas": [SCIM_ERROR_SCHEMA], "detail": str(e), "status": "400"})
    finally:
        db.close()


@router.delete("/api/scim/v2/Users/{user_id}", status_code=204)
def scim_user_delete(user_id: str, request: Request):
    """Deprovision user via SCIM 2.0 DELETE (disables account and invalidates sessions)."""
    db = _db()
    try:
        inst_id = _require_scim_institution(request, db)
        scim_delete_user(db, inst_id, user_id)
        return Response(status_code=204)
    except ValueError as e:
        raise HTTPException(404, {"schemas": [SCIM_ERROR_SCHEMA], "detail": str(e), "status": "404"})
    finally:
        db.close()


@router.get("/api/scim/v2/Groups")
def scim_groups_get(request: Request):
    """List SCIM groups for the institution."""
    db = _db()
    try:
        inst_id = _require_scim_institution(request, db)
        return {
            "schemas": [SCIM_LIST_SCHEMA],
            "totalResults": 0,
            "startIndex": 1,
            "itemsPerPage": 0,
            "Resources": [],
        }
    finally:
        db.close()


# =============================================================================
# 3. CRYPTOGRAPHIC DEPARTMENTAL AUDIT LOGS
# =============================================================================

@router.get("/api/audit/logs")
def get_audit_logs_endpoint(
    request: Request,
    department: str | None = None,
    action: str | None = None,
    outcome: str | None = None,
    actor_id: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    limit: int = 100,
    offset: int = 0,
):
    """Query departmental audit logs with tenant isolation and cryptographic metadata."""
    db = _db()
    try:
        admin = _require_admin(request, db)
        inst_id = None if admin["role"] == "platform_admin" else admin["institution_id"]
        return query_audit_logs(
            db,
            institution_id=inst_id,
            department=department,
            action=action,
            actor_user_id=actor_id,
            outcome=outcome,
            start_date=start_date,
            end_date=end_date,
            limit=limit,
            offset=offset,
        )
    finally:
        db.close()


@router.get("/api/audit/verify-chain")
def verify_audit_chain_endpoint(request: Request):
    """Cryptographically verify the tamper-evident SHA-256 hash chain of the audit log."""
    db = _db()
    try:
        admin = _require_admin(request, db)
        inst_id = None if admin["role"] == "platform_admin" else admin["institution_id"]
        return verify_audit_log_chain(db, institution_id=inst_id)
    finally:
        db.close()


@router.get("/api/audit/export")
def export_audit_logs_endpoint(request: Request, format: str = "csv"):
    """Export compliance audit events in CSV or JSON format."""
    db = _db()
    try:
        admin = _require_admin(request, db)
        inst_id = None if admin["role"] == "platform_admin" else admin["institution_id"]
        if format.lower() == "json":
            data = query_audit_logs(db, institution_id=inst_id, limit=5000)
            return data
        csv_data = export_audit_logs_csv(db, institution_id=inst_id)
        return Response(
            content=csv_data,
            media_type="text/csv",
            headers={"Content-Disposition": f"attachment; filename=audit_export_{inst_id or 'all'}.csv"},
        )
    finally:
        db.close()


# =============================================================================
# 4. MULTI-TENANT INSTITUTION ADMINISTRATION
# =============================================================================

@router.get("/api/admin/institutions")
def list_institutions_endpoint(request: Request):
    """List all registered institutional tenants."""
    db = _db()
    try:
        admin = _require_admin(request, db)
        if admin["role"] != "platform_admin":
            inst = get_institution_usage(db, admin["institution_id"])
            return {"institutions": [inst]}
        return {"institutions": list_institutions(db)}
    finally:
        db.close()


class CreateInstitutionRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    institution_id: str | None = None


@router.post("/api/admin/institutions")
def create_institution_endpoint(body: CreateInstitutionRequest, request: Request):
    """Create a new institution tenant."""
    db = _db()
    try:
        admin = _require_admin(request, db, allow_institution_admin=False)
        return create_institution(db, name=body.name, institution_id=body.institution_id)
    except ValueError as e:
        raise HTTPException(400, str(e))
    finally:
        db.close()


class SuspendInstitutionRequest(BaseModel):
    reason: str = Field(default="Administrative policy suspension", max_length=500)


@router.post("/api/admin/institutions/{institution_id}/suspend")
def suspend_institution_endpoint(institution_id: str, body: SuspendInstitutionRequest, request: Request):
    """Suspend an institution, revoking active sessions and SCIM tokens."""
    db = _db()
    try:
        admin = _require_admin(request, db, allow_institution_admin=False)
        return suspend_institution(db, institution_id, reason=body.reason)
    except ValueError as e:
        raise HTTPException(404, str(e))
    finally:
        db.close()


@router.post("/api/admin/institutions/{institution_id}/reactivate")
def reactivate_institution_endpoint(institution_id: str, request: Request):
    """Reactivate a suspended institution tenant."""
    db = _db()
    try:
        admin = _require_admin(request, db, allow_institution_admin=False)
        return reactivate_institution(db, institution_id)
    except ValueError as e:
        raise HTTPException(404, str(e))
    finally:
        db.close()


@router.get("/api/admin/institutions/{institution_id}/usage")
def institution_usage_endpoint(institution_id: str, request: Request):
    """Retrieve tenant resource usage, student counts, and clinical performance metrics."""
    db = _db()
    try:
        admin = _require_admin(request, db)
        if admin["role"] != "platform_admin" and admin["institution_id"] != institution_id:
            raise HTTPException(403, "Cannot view resource usage for another institution.")
        return get_institution_usage(db, institution_id)
    except ValueError as e:
        raise HTTPException(404, str(e))
    finally:
        db.close()


class IssueScimTokenRequest(BaseModel):
    description: str = Field(default="SCIM 2.0 Directory Token", max_length=200)


@router.post("/api/admin/institutions/{institution_id}/scim-tokens")
def issue_scim_token_endpoint(institution_id: str, body: IssueScimTokenRequest, request: Request):
    """Issue a new SCIM 2.0 bearer token for institutional directory automation."""
    db = _db()
    try:
        admin = _require_admin(request, db)
        if admin["role"] != "platform_admin" and admin["institution_id"] != institution_id:
            raise HTTPException(403, "Cannot issue SCIM tokens for another institution.")
        raw_token = issue_scim_token(db, institution_id, description=body.description)
        return {
            "institution_id": institution_id,
            "scim_token": raw_token,
            "raw_token": raw_token,
            "token_type": "Bearer",
            "description": body.description,
            "notice": "Copy this token securely. It will not be shown again in full.",
        }
    except ValueError as e:
        raise HTTPException(400, str(e))
    finally:
        db.close()


# =============================================================================
# 5. INSTITUTIONAL USER & ROLE PROVISIONING API
# =============================================================================

class AdminCreateUserRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    display_name: str = Field(min_length=2, max_length=100)
    password: str = Field(min_length=12, max_length=1024)
    role: str = Field(min_length=2, max_length=40)
    institution_id: str | None = None


class InstitutionOnboardingRequest(BaseModel):
    registration_policy: str = Field(pattern=r"^(approval_required|domain_verified|invite_only|closed)$")
    allowed_domains: list[str] = Field(default_factory=list)


class CreateInvitationRequest(BaseModel):
    role: str = Field(default="medical_student", min_length=2, max_length=40)
    max_uses: int = Field(default=1, ge=1, le=500)
    lifetime_hours: int = Field(default=168, ge=1, le=2160)


@router.patch("/api/admin/institutions/{institution_id}/onboarding")
def update_institution_onboarding_endpoint(
    institution_id: str,
    body: InstitutionOnboardingRequest,
    request: Request,
):
    """Configure controlled learner registration policy and verified email domains for an institution."""
    db = _db()
    try:
        admin = _require_admin(request, db)
        if admin["role"] != "platform_admin" and admin["institution_id"] != institution_id:
            raise HTTPException(403, "Cannot modify onboarding policy for another institution.")
        return update_institution_onboarding(
            db,
            institution_id=institution_id,
            registration_policy=body.registration_policy,
            allowed_domains=body.allowed_domains,
            actor_user_id=admin["user_id"],
        )
    except ValueError as e:
        raise HTTPException(400, str(e))
    finally:
        db.close()


@router.post("/api/admin/institutions/{institution_id}/invitations")
def create_institution_invitation_endpoint(
    institution_id: str,
    body: CreateInvitationRequest,
    request: Request,
):
    """Issue a hashed institutional learner invitation code scoped strictly to the authorized tenant."""
    db = _db()
    try:
        admin = _require_admin(request, db)
        if admin["role"] != "platform_admin" and admin["institution_id"] != institution_id:
            raise HTTPException(403, "Cannot issue invitation codes for another institution.")
        invite = create_institution_invitation(
            db,
            institution_id=institution_id,
            role=body.role,
            created_by_user_id=admin["user_id"],
            max_uses=body.max_uses,
            lifetime_hours=body.lifetime_hours,
        )
        write_audit_event(
            db,
            actor_user_id=admin["user_id"],
            institution_id=institution_id,
            action="admin.invitation_created",
            resource_type="institution_invitation",
            resource_id=invite["invite_id"],
            outcome="success",
        )
        db.commit()
        return invite
    except ValueError as e:
        raise HTTPException(400, str(e))
    finally:
        db.close()


class AdminUpdateUserRequest(BaseModel):
    role: str | None = Field(default=None, min_length=2, max_length=40)
    status: str | None = Field(default=None, pattern=r"^(active|disabled|locked|pending_approval)$")
    display_name: str | None = Field(default=None, min_length=2, max_length=100)


@router.get("/api/admin/users")
def list_admin_users_endpoint(
    request: Request,
    institution_id: str | None = None,
    role: str | None = None,
    limit: int = 200,
):
    """List institutional users scoped strictly by tenant permissions."""
    db = _db()
    try:
        admin = _require_admin(request, db)
        target_inst = institution_id if admin["role"] == "platform_admin" else admin["institution_id"]
        users = list_users_for_admin(db, institution_id=target_inst, role=role, limit=limit)
        return {"users": users, "total": len(users)}
    finally:
        db.close()


@router.post("/api/admin/users")
def create_admin_user_endpoint(body: AdminCreateUserRequest, request: Request):
    """Provision a role-isolated faculty, clinical staff, learner, or admin account inside a tenant."""
    db = _db()
    try:
        admin = _require_admin(request, db)
        target_role = body.role.strip().casefold()
        if target_role not in ALLOWED_ROLES:
            raise HTTPException(400, f"Unsupported role '{target_role}'.")

        if admin["role"] == "platform_admin":
            target_inst = None if target_role == "platform_admin" else (body.institution_id or "").strip()
            if target_role in INSTITUTION_SCOPED_ROLES and not target_inst:
                raise HTTPException(400, "institution_id is required for institution-scoped roles.")
        else:
            if target_role == "platform_admin":
                raise HTTPException(403, "Only platform administrators may provision platform_admin accounts.")
            if body.institution_id and body.institution_id != admin["institution_id"]:
                raise HTTPException(403, "Cannot provision accounts outside your own institution.")
            target_inst = admin["institution_id"]

        if target_inst:
            inst = db.execute("SELECT status FROM institutions WHERE institution_id=?", (target_inst,)).fetchone()
            if not inst or inst["status"] != "active":
                raise HTTPException(400, "Target institution does not exist or is suspended.")

        try:
            uid = create_user(
                db,
                email=body.email,
                display_name=body.display_name,
                password=body.password,
                role=target_role,
                institution_id=target_inst,
            )
        except sqlite3.IntegrityError:
            raise HTTPException(409, "An account with this email address already exists.")
        except ValueError as e:
            raise HTTPException(400, str(e))

        write_audit_event(
            db,
            actor_user_id=admin["user_id"],
            institution_id=target_inst,
            action="admin.user_provisioned",
            resource_type="user",
            resource_id=uid,
            outcome="success",
        )
        db.commit()
        created = list_users_for_admin(db, institution_id=target_inst)
        user_row = next((u for u in created if u["user_id"] == uid), None)
        return {"user": user_row}
    finally:
        db.close()


@router.patch("/api/admin/users/{user_id}")
def update_admin_user_endpoint(user_id: str, body: AdminUpdateUserRequest, request: Request):
    """Update a user's role, display name, or active status within strict tenant boundaries."""
    db = _db()
    try:
        admin = _require_admin(request, db)
        updated = update_user_by_admin(
            db,
            target_user_id=user_id,
            actor=admin,
            role=body.role,
            status=body.status,
            display_name=body.display_name,
        )
        db.commit()
        return {"user": updated}
    except LookupError as e:
        raise HTTPException(404, str(e))
    except PermissionError as e:
        raise HTTPException(403, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))
    finally:
        db.close()


@router.post("/api/admin/users/{user_id}/password-reset")
def admin_issue_password_reset_endpoint(user_id: str, request: Request):
    """Issue a single-use password reset token for a user within strict tenant boundaries."""
    db = _db()
    try:
        admin = _require_admin(request, db)
        target = db.execute("SELECT user_id, institution_id, role, status FROM users WHERE user_id=?", (user_id,)).fetchone()
        if not target:
            raise HTTPException(404, "User account not found.")
        if admin["role"] != "platform_admin":
            if target["role"] == "platform_admin" or target["institution_id"] != admin["institution_id"]:
                raise HTTPException(403, "Cannot issue password recovery tokens outside your institution.")
        try:
            issued = issue_password_reset_token(db, user_id=user_id, issued_by_user_id=admin["user_id"])
        except ValueError as e:
            raise HTTPException(400, str(e))
        write_audit_event(
            db,
            actor_user_id=admin["user_id"],
            institution_id=target["institution_id"],
            action="admin.password_reset_issued",
            resource_type="user",
            resource_id=user_id,
            outcome="success",
        )
        db.commit()
        return {
            **issued,
            "notice": "Deliver this single-use reset token via an approved institutional channel. It expires in 30 minutes.",
        }
    finally:
        db.close()
