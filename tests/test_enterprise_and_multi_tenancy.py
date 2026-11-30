"""Comprehensive automated test suite for Stage 5: Enterprise SSO, SCIM 2.0, Cryptographic Departmental Audit Logs, Multi-Tenancy, and Disaster Recovery.
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))

import main
import auth_routes
import enterprise_routes
from enterprise import (
    GENESIS_HASH,
    compute_audit_hash,
    configure_sso,
    create_institution,
    init_enterprise_schema,
    issue_scim_token,
    query_audit_logs,
    resolve_scim_token,
    suspend_institution,
    verify_audit_log_chain,
    write_departmental_audit,
)
from hospital_workflows import init_hospital_schema
from identity import create_user, init_identity_schema, issue_session, resolve_session
from scripts.disaster_recovery_check import run_disaster_recovery_drill


@pytest.fixture
def client_and_db(tmp_path, monkeypatch):
    test_db_path = tmp_path / "test_enterprise_sim.db"
    monkeypatch.setattr(main, "DB_PATH", test_db_path)
    monkeypatch.setattr(enterprise_routes, "DB_PATH", test_db_path)
    monkeypatch.setattr(auth_routes, "DB_PATH", test_db_path)
    monkeypatch.setattr(main, "APP_ENV", "production")
    monkeypatch.setenv("CORS_ORIGINS", "https://sim.example.org")
    monkeypatch.setattr(main, "validate_production_configuration", lambda: None)
    monkeypatch.setenv("CLINICAL_SIM_DB", str(test_db_path))

    # Initialize schemas
    conn = sqlite3.connect(test_db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    main.init_db()
    init_enterprise_schema(conn)

    # Seed Platform Admin
    p_admin_id = create_user(
        conn,
        email="platform-admin@bestie-sim.org",
        display_name="Global Platform Admin",
        password="SuperSecretPassword123!",
        role="platform_admin",
        institution_id=None,
    )
    p_admin_tok = issue_session(conn, p_admin_id)

    # Seed Institution 1 (Rwanda Military Hospital Teaching Unit)
    inst1 = create_institution(conn, name="Rwanda Teaching Hospital", institution_id="inst-rwanda-01")
    inst1_admin_id = create_user(
        conn,
        email="admin@rwanda-med.edu",
        display_name="Dean Dr. Kalisa",
        password="SuperSecretPassword123!",
        role="institution_admin",
        institution_id="inst-rwanda-01",
    )
    inst1_admin_tok = issue_session(conn, inst1_admin_id)

    # Seed Institution 2 (Kigali Health Sciences)
    inst2 = create_institution(conn, name="Kigali Health Sciences", institution_id="inst-kigali-02")
    inst2_admin_id = create_user(
        conn,
        email="admin@kigali-hs.ac.rw",
        display_name="Prof. Mukamana",
        password="SuperSecretPassword123!",
        role="institution_admin",
        institution_id="inst-kigali-02",
    )
    inst2_admin_tok = issue_session(conn, inst2_admin_id)

    conn.commit()
    conn.close()

    client = TestClient(main.app)
    return {
        "client": client,
        "db_path": test_db_path,
        "p_admin_tok": p_admin_tok,
        "inst1_admin_tok": inst1_admin_tok,
        "inst2_admin_tok": inst2_admin_tok,
    }


# =============================================================================
# 1. ENTERPRISE SINGLE SIGN-ON (SSO) TESTS
# =============================================================================

def test_enterprise_sso_lifecycle_and_jit_provisioning(client_and_db):
    client = client_and_db["client"]
    p_admin_tok = client_and_db["p_admin_tok"]

    # 1. Configure OIDC SSO metadata for inst-rwanda-01
    cfg_resp = client.post(
        "/api/admin/sso",
        headers={"Authorization": f"Bearer {p_admin_tok}"},
        json={
            "institution_id": "inst-rwanda-01",
            "idp_type": "oidc",
            "issuer": "https://idp.rwanda-med.edu",
            "authorization_endpoint": "https://idp.rwanda-med.edu/auth",
            "token_endpoint": "https://idp.rwanda-med.edu/token",
            "client_id": "bestie-sim-rwanda-client",
            "client_secret": "secure-sso-secret-999",
            "domain_hint": "rwanda-med.edu",
            "default_role": "medical_student",
            "is_active": True,
        },
    )
    assert cfg_resp.status_code == 200, cfg_resp.text
    data = cfg_resp.json()
    assert data["institution_id"] == "inst-rwanda-01"
    assert data["domain_hint"] == "@rwanda-med.edu"
    assert data["client_id"] == "bestie-sim-rwanda-client"

    # 2. Email domain lookup explicitly reports SSO disabled until verified IdP exchange is enabled
    lookup_resp = client.get("/api/auth/sso/lookup?email=claude.habimana@rwanda-med.edu")
    assert lookup_resp.status_code == 200
    lookup_data = lookup_resp.json()
    assert lookup_data["sso_enabled"] is False
    assert lookup_data["sso_available"] is False
    assert lookup_data["configured"] is True

    # 3. Public SSO config check never leaks secrets and reports sso_available=False
    pub_resp = client.get("/api/auth/sso/config/inst-rwanda-01")
    assert pub_resp.status_code == 200
    assert "client_secret" not in pub_resp.json()
    assert "client_secret_hash" not in pub_resp.json()
    assert pub_resp.json()["sso_available"] is False

    # 4. Initiate SSO flow fails closed (501) until verified OIDC/PKCE/JWKS exchange is implemented
    init_resp = client.post(
        "/api/auth/sso/login",
        json={"institution_id": "inst-rwanda-01", "redirect_uri": "https://bestie-clinical-sim.edu/callback"},
    )
    assert init_resp.status_code == 501

    # 5. SSO callback MUST fail closed (501) and NEVER trust client-supplied identity/role claims
    #    (prevents account takeover of existing institution_admin@rwanda-med.edu)
    cb_resp = client.post(
        "/api/auth/sso/callback",
        json={
            "state_token": "forged-or-captured-state",
            "code": "auth-code-12345",
            "assertion_claims": {
                "email": "admin@rwanda-med.edu",
                "name": "Impersonated Dean",
                "role": "institution_admin",
            },
        },
    )
    assert cb_resp.status_code == 501, cb_resp.text
    assert "access_token" not in cb_resp.json()

    # Verify the blocked SSO callback was audit logged
    audit_resp = client.get(
        "/api/audit/logs?action=sso:callback_rejected_unverified",
        headers={"Authorization": f"Bearer {p_admin_tok}"},
    )
    assert audit_resp.status_code == 200
    assert audit_resp.json()["total"] >= 1

    # 6. SAML 2.0 SP Metadata Export remains available for IdP pre-registration
    meta_resp = client.get("/api/auth/sso/metadata/inst-rwanda-01")
    assert meta_resp.status_code == 200
    assert meta_resp.headers["content-type"].startswith("application/xml")
    assert "<md:EntityDescriptor" in meta_resp.text
    assert "AssertionConsumerService" in meta_resp.text


# =============================================================================
# 2. SCIM 2.0 DIRECTORY & ROSTER PROVISIONING TESTS (RFC 7643 / RFC 7644)
# =============================================================================

def test_scim_2_directory_provisioning_endpoints(client_and_db):
    client = client_and_db["client"]
    inst1_admin_tok = client_and_db["inst1_admin_tok"]

    # 1. Issue SCIM token for inst-rwanda-01
    tok_resp = client.post(
        "/api/admin/institutions/inst-rwanda-01/scim-tokens",
        headers={"Authorization": f"Bearer {inst1_admin_tok}"},
        json={"description": "Entra ID Provisioning Agent"},
    )
    assert tok_resp.status_code == 200
    scim_token = tok_resp.json()["scim_token"]
    assert scim_token.startswith("scim_")

    scim_headers = {"Authorization": f"Bearer {scim_token}"}

    # 2. ServiceProviderConfig discovery
    spc_resp = client.get("/api/scim/v2/ServiceProviderConfig")
    assert spc_resp.status_code == 200
    assert spc_resp.json()["schemas"] == ["urn:ietf:params:scim:schemas:core:2.0:ServiceProviderConfig"]
    assert spc_resp.json()["patch"]["supported"] is True

    # 3. Create User via SCIM POST
    new_user_payload = {
        "schemas": ["urn:ietf:params:scim:schemas:core:2.0:User"],
        "userName": "diane.ingabire@rwanda-med.edu",
        "displayName": "Diane Ingabire",
        "name": {
            "formatted": "Diane Ingabire",
            "givenName": "Diane",
            "familyName": "Ingabire",
        },
        "emails": [{"value": "diane.ingabire@rwanda-med.edu", "primary": True}],
        "userType": "medical_student",
        "active": True,
    }
    create_resp = client.post("/api/scim/v2/Users", headers=scim_headers, json=new_user_payload)
    assert create_resp.status_code == 201, create_resp.text
    scim_user = create_resp.json()
    assert scim_user["userName"] == "diane.ingabire@rwanda-med.edu"
    assert scim_user["active"] is True
    uid = scim_user["id"]

    # 4. Conflict on duplicate userName
    dup_resp = client.post("/api/scim/v2/Users", headers=scim_headers, json=new_user_payload)
    assert dup_resp.status_code == 409

    # 5. Get User by ID
    get_resp = client.get(f"/api/scim/v2/Users/{uid}", headers=scim_headers)
    assert get_resp.status_code == 200
    assert get_resp.json()["id"] == uid

    # 6. List Users with filter
    filter_resp = client.get('/api/scim/v2/Users?filter=userName eq "diane.ingabire@rwanda-med.edu"', headers=scim_headers)
    assert filter_resp.status_code == 200
    list_data = filter_resp.json()
    assert list_data["totalResults"] == 1
    assert list_data["Resources"][0]["userName"] == "diane.ingabire@rwanda-med.edu"

    # 7. Patch User (Deprovision / Deactivate)
    patch_resp = client.patch(
        f"/api/scim/v2/Users/{uid}",
        headers=scim_headers,
        json={
            "schemas": ["urn:ietf:params:scim:api:messages:2.0:PatchOp"],
            "Operations": [{"op": "replace", "path": "active", "value": False}],
        },
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["active"] is False

    # 8. Delete User
    del_resp = client.delete(f"/api/scim/v2/Users/{uid}", headers=scim_headers)
    assert del_resp.status_code == 204

    # 9. Verify SCIM token from inst-rwanda-01 CANNOT access inst-kigali-02 users (Tenant boundary)
    cross_resp = client.get(f"/api/scim/v2/Users/{client_and_db['inst2_admin_tok']}", headers=scim_headers)
    assert cross_resp.status_code == 404


# =============================================================================
# 3. CRYPTOGRAPHIC TAMPER-EVIDENT DEPARTMENTAL AUDIT LOG TESTS
# =============================================================================

def test_cryptographic_audit_hash_chain_and_departmental_filtering(client_and_db):
    client = client_and_db["client"]
    p_admin_tok = client_and_db["p_admin_tok"]
    db_path = client_and_db["db_path"]

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row

    # Record departmental events across Resus, Cardiology, Pharmacy, and Lab
    ev1 = write_departmental_audit(
        conn,
        actor_user_id="u-dr-mensah",
        actor_role="doctor",
        institution_id="inst-rwanda-01",
        department="resus",
        action="patient:triage_assess",
        resource_type="patient",
        resource_id="pt-2026-001",
        outcome="success",
        metadata={"priority": "P1"},
    )
    ev2 = write_departmental_audit(
        conn,
        actor_user_id="u-dr-habimana",
        actor_role="pharmacist",
        institution_id="inst-rwanda-01",
        department="pharmacy",
        action="prescription:verify",
        resource_type="prescription",
        resource_id="rx-101",
        outcome="success",
        metadata={"medication": "ceftriaxone"},
    )
    ev3 = write_departmental_audit(
        conn,
        actor_user_id="u-nurse-amina",
        actor_role="nurse",
        institution_id="inst-rwanda-01",
        department="cardio",
        action="investigation:ecg",
        resource_type="investigation",
        resource_id="inv-909",
        outcome="success",
    )
    conn.commit()

    # 1. Verify cryptographic hash chain matches mathematically
    chain_check = verify_audit_log_chain(conn, institution_id="inst-rwanda-01")
    assert chain_check["is_valid"] is True
    assert chain_check["verified_events_count"] >= 3
    assert chain_check["status"] == "cryptographically_verified"

    # 2. Query departmental audit via API
    api_resp = client.get(
        "/api/audit/logs?department=resus",
        headers={"Authorization": f"Bearer {p_admin_tok}"},
    )
    assert api_resp.status_code == 200
    resus_events = api_resp.json()["events"]
    assert any(e["event_id"] == ev1 for e in resus_events)
    assert not any(e["event_id"] == ev2 for e in resus_events)

    # 3. CSV Export API
    csv_resp = client.get(
        "/api/audit/export?format=csv",
        headers={"Authorization": f"Bearer {p_admin_tok}"},
    )
    assert csv_resp.status_code == 200
    assert "Event ID,Timestamp,Institution,Department" in csv_resp.text
    assert "resus" in csv_resp.text
    assert "pharmacy" in csv_resp.text

    # 4. Tampering detection test: An attacker tampering with the database directly
    conn.execute("DROP TRIGGER IF EXISTS audit_events_no_update")
    conn.execute("UPDATE audit_events SET event_hash='tampered_corrupt_hash_999' WHERE event_id=?", (ev2,))
    conn.commit()

    tamper_check = verify_audit_log_chain(conn, institution_id="inst-rwanda-01")
    assert tamper_check["is_valid"] is False
    assert tamper_check["broken_at_event_id"] == ev2
    assert "Hash tampering detected" in tamper_check["reason"]

    conn.close()


# =============================================================================
# 4. MULTI-TENANT INSTITUTIONAL ADMINISTRATION & ISOLATION TESTS
# =============================================================================

def test_multi_tenant_administration_suspension_and_isolation(client_and_db):
    client = client_and_db["client"]
    p_admin_tok = client_and_db["p_admin_tok"]
    inst1_admin_tok = client_and_db["inst1_admin_tok"]

    # 1. Platform Admin lists all institutions
    list_resp = client.get(
        "/api/admin/institutions",
        headers={"Authorization": f"Bearer {p_admin_tok}"},
    )
    assert list_resp.status_code == 200
    inst_ids = [i["institution_id"] for i in list_resp.json()["institutions"]]
    assert "inst-rwanda-01" in inst_ids
    assert "inst-kigali-02" in inst_ids

    # 2. Institution Admin is restricted to their own institution
    inst_admin_resp = client.get(
        "/api/admin/institutions",
        headers={"Authorization": f"Bearer {inst1_admin_tok}"},
    )
    assert inst_admin_resp.status_code == 200
    assert len(inst_admin_resp.json()["institutions"]) == 1
    assert inst_admin_resp.json()["institutions"][0]["institution_id"] == "inst-rwanda-01"

    # 3. Resource usage & metrics endpoint
    usage_resp = client.get(
        "/api/admin/institutions/inst-rwanda-01/usage",
        headers={"Authorization": f"Bearer {inst1_admin_tok}"},
    )
    assert usage_resp.status_code == 200
    usage = usage_resp.json()
    assert usage["institution_id"] == "inst-rwanda-01"
    assert "student_count" in usage
    assert "faculty_count" in usage

    # 4. Cross-tenant attempt: inst1 admin cannot view inst2 usage
    cross_usage = client.get(
        "/api/admin/institutions/inst-kigali-02/usage",
        headers={"Authorization": f"Bearer {inst1_admin_tok}"},
    )
    assert cross_usage.status_code == 403

    # 5. Suspend Institution 2
    suspend_resp = client.post(
        "/api/admin/institutions/inst-kigali-02/suspend",
        headers={"Authorization": f"Bearer {p_admin_tok}"},
        json={"reason": "Semester end rotation audit"},
    )
    assert suspend_resp.status_code == 200
    assert suspend_resp.json()["status"] == "suspended"

    # 6. Verify suspended institution's admin session was immediately revoked
    revoked_check = client.get(
        "/api/admin/institutions",
        headers={"Authorization": f"Bearer {client_and_db['inst2_admin_tok']}"},
    )
    assert revoked_check.status_code == 401

    # 7. Reactivate Institution 2
    reactivate_resp = client.post(
        "/api/admin/institutions/inst-kigali-02/reactivate",
        headers={"Authorization": f"Bearer {p_admin_tok}"},
    )
    assert reactivate_resp.status_code == 200
    assert reactivate_resp.json()["status"] == "active"


# =============================================================================
# 5. DISASTER RECOVERY DRILL TEST
# =============================================================================

def test_disaster_recovery_backup_and_cold_start_restoration(client_and_db, tmp_path):
    source_db = client_and_db["db_path"]
    work_dir = tmp_path / "dr_work"
    work_dir.mkdir(parents=True, exist_ok=True)

    report = run_disaster_recovery_drill(source_db, work_dir)
    assert report["passed"] is True
    assert len(report["steps"]) >= 5
    for s in report["steps"]:
        assert s["status"] == "passed"
