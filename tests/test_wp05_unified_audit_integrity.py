"""WP-05 regression tests: Unified Cryptographic Audit Logging & Integrity Verification.

Verifies every WP-05 acceptance criterion:
  1. Ordinary identity/auth/exam audit events (identity.write_audit_event) and departmental
     audit events (enterprise.write_departmental_audit) share one unified hash chain.
  2. Canonical hash covers ALL protected fields including metadata_json, actor_role,
     session_id, client_ip, action, outcome, resource_type, resource_id, created_at.
  3. Database triggers prevent unauthorized UPDATE/DELETE on audit_events and deletion or
     regression on audit_chain_heads.
  4. Deleting a head, middle, tail, or all events breaks verification.
  5. Inserting an unhashed event (event_hash IS NULL) causes verification failure (never skipped).
  6. Reordering historical events breaks verification.
  7. External signing secret separation (AUDIT_SIGNING_SECRET / AUDIT_SIGNING_KEY_FILE):
     - Secret is never persisted in SQLite.
     - Wrong or missing secret fails verification closed.
     - Unkeyed sha256 downgrade while external secret is active is rejected.
  8. Concurrent multi-threaded audit writes across independent SQLite connections produce
     an unbroken, strictly sequential, cryptographically valid chain.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import sqlite3
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))

import auth_routes
import enterprise_routes
import main
from audit_service import (
    ALG_HMAC_SHA256,
    ALG_SHA256,
    GENESIS_HASH,
    PLATFORM_TENANT_KEY,
    compute_canonical_audit_hash,
    init_audit_schema,
    verify_audit_chain,
    write_unified_audit_event,
)
from enterprise import (
    init_enterprise_schema,
    verify_audit_log_chain,
    write_departmental_audit,
)
from identity import create_user, init_identity_schema, issue_session, write_audit_event


def _make_db(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, timeout=20)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    init_identity_schema(conn)
    init_enterprise_schema(conn)
    conn.execute(
        "INSERT OR IGNORE INTO institutions(institution_id, name, created_at) VALUES (?, ?, ?)",
        ("inst-alpha", "Alpha Medical University", "2026-01-01T00:00:00+00:00"),
    )
    conn.execute(
        "INSERT OR IGNORE INTO institutions(institution_id, name, created_at) VALUES (?, ?, ?)",
        ("inst-beta", "Beta Teaching Hospital", "2026-01-01T00:00:00+00:00"),
    )
    conn.commit()
    return conn


def test_unified_chain_links_identity_and_departmental_writers(tmp_path, monkeypatch):
    monkeypatch.delenv("AUDIT_SIGNING_SECRET", raising=False)
    monkeypatch.delenv("AUDIT_SIGNING_KEY_FILE", raising=False)
    conn = _make_db(tmp_path / "wp05_unified.db")
    try:
        user_id = create_user(
            conn,
            email="student@alpha.edu",
            display_name="Alpha Student",
            password="StrongTestPassword!2026",
            role="medical_student",
            institution_id="inst-alpha",
        )
        # Interleave ordinary identity audit events with departmental audit events
        ev1 = write_audit_event(
            conn,
            actor_user_id=user_id,
            institution_id="inst-alpha",
            action="auth.login",
            resource_type="session",
            resource_id="sess-01",
            outcome="success",
            metadata_json=json.dumps({"channel": "web", "mfa": False}),
        )
        ev2 = write_departmental_audit(
            conn,
            actor_user_id=user_id,
            actor_role="medical_student",
            institution_id="inst-alpha",
            department="resus",
            session_id=101,
            client_ip="10.0.0.5",
            action="patient.assess",
            resource_type="session",
            resource_id="101",
            outcome="success",
            metadata={"news2": 8},
        )
        ev3 = write_audit_event(
            conn,
            actor_user_id=user_id,
            institution_id="inst-alpha",
            action="exam.action_rejected",
            resource_type="session",
            resource_id="101",
            outcome="denied",
            metadata_json=json.dumps({"reason": "exam_expired"}),
        )
        # Also write platform-scoped (institution_id=None) events via both writers
        ev_p1 = write_audit_event(
            conn,
            actor_user_id=None,
            institution_id=None,
            action="auth.login_throttled",
            resource_type="auth",
            resource_id=None,
            outcome="denied",
            metadata_json=json.dumps({"ip": "203.0.113.10"}),
        )
        ev_p2 = write_departmental_audit(
            conn,
            actor_user_id=None,
            institution_id=None,
            department="platform",
            action="tenant.created",
            resource_type="institution",
            resource_id="inst-alpha",
            outcome="success",
        )
        conn.commit()

        rows = conn.execute(
            "SELECT event_id, chain_seq, previous_event_hash, event_hash, hash_algorithm "
            "FROM audit_events WHERE institution_id='inst-alpha' ORDER BY rowid ASC"
        ).fetchall()
        assert [r["event_id"] for r in rows] == [ev1, ev2, ev3]
        assert [r["chain_seq"] for r in rows] == [1, 2, 3]
        assert rows[0]["previous_event_hash"] == GENESIS_HASH
        assert rows[1]["previous_event_hash"] == rows[0]["event_hash"]
        assert rows[2]["previous_event_hash"] == rows[1]["event_hash"]
        assert all(r["hash_algorithm"] == ALG_SHA256 for r in rows)

        platform_rows = conn.execute(
            "SELECT event_id, chain_seq, previous_event_hash, event_hash "
            "FROM audit_events WHERE institution_id IS NULL ORDER BY rowid ASC"
        ).fetchall()
        assert [r["event_id"] for r in platform_rows] == [ev_p1, ev_p2]
        assert [r["chain_seq"] for r in platform_rows] == [1, 2]
        assert platform_rows[1]["previous_event_hash"] == platform_rows[0]["event_hash"]

        inst_res = verify_audit_log_chain(conn, institution_id="inst-alpha")
        assert inst_res["is_valid"] is True
        assert inst_res["verified_events_count"] == 3
        assert inst_res["status"] == "cryptographically_verified"

        all_res = verify_audit_log_chain(conn)
        assert all_res["is_valid"] is True
        assert all_res["verified_events_count"] == 5
        assert all_res["verified_tenants_count"] == 2
    finally:
        conn.close()


def test_db_triggers_block_mutation_and_head_regression(tmp_path):
    conn = _make_db(tmp_path / "wp05_triggers.db")
    try:
        ev1 = write_audit_event(
            conn,
            actor_user_id=None,
            institution_id="inst-alpha",
            action="security.check",
            resource_type="system",
            resource_id="r1",
            outcome="success",
        )
        conn.commit()

        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            conn.execute("UPDATE audit_events SET outcome='failure' WHERE event_id=?", (ev1,))

        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            conn.execute("DELETE FROM audit_events WHERE event_id=?", (ev1,))

        with pytest.raises(sqlite3.IntegrityError, match="cannot be deleted"):
            conn.execute("DELETE FROM audit_chain_heads WHERE tenant_key='inst-alpha'")

        with pytest.raises(sqlite3.IntegrityError, match="cannot regress"):
            conn.execute(
                "UPDATE audit_chain_heads SET last_seq=0, event_count=0 WHERE tenant_key='inst-alpha'"
            )
    finally:
        conn.close()


@pytest.mark.parametrize(
    "tamper_sql,tamper_param",
    [
        ("UPDATE audit_events SET metadata_json=? WHERE event_id=?", '{"tampered":true}'),
        ("UPDATE audit_events SET action=? WHERE event_id=?", "auth.forged_action"),
        ("UPDATE audit_events SET outcome=? WHERE event_id=?", "failure"),
        ("UPDATE audit_events SET resource_id=? WHERE event_id=?", "res-forged"),
        ("UPDATE audit_events SET actor_role=? WHERE event_id=?", "platform_admin"),
        ("UPDATE audit_events SET client_ip=? WHERE event_id=?", "198.51.100.99"),
        ("UPDATE audit_events SET session_id=? WHERE event_id=?", 9999),
        ("UPDATE audit_events SET created_at=? WHERE event_id=?", "2020-01-01T00:00:00+00:00"),
    ],
)
def test_modifying_any_protected_field_breaks_verification(tmp_path, tamper_sql, tamper_param):
    conn = _make_db(tmp_path / "wp05_tamper_fields.db")
    try:
        ev1 = write_departmental_audit(
            conn,
            actor_user_id=None,
            actor_role="doctor",
            institution_id="inst-alpha",
            department="resus",
            session_id=42,
            client_ip="10.1.2.3",
            action="prescription.created",
            resource_type="prescription",
            resource_id="rx-001",
            outcome="success",
            metadata={"drug": "oxygen", "dose": "15L/min"},
        )
        write_audit_event(
            conn,
            actor_user_id=None,
            institution_id="inst-alpha",
            action="session.submitted",
            resource_type="session",
            resource_id="42",
            outcome="success",
        )
        conn.commit()

        assert verify_audit_log_chain(conn, institution_id="inst-alpha")["is_valid"] is True

        # Simulate privileged DB tampering bypassing triggers
        conn.execute("DROP TRIGGER IF EXISTS audit_events_no_update")
        conn.execute(tamper_sql, (tamper_param, ev1))
        conn.commit()

        res = verify_audit_log_chain(conn, institution_id="inst-alpha")
        assert res["is_valid"] is False
        assert res["broken_at_event_id"] == ev1
        assert "Hash tampering detected" in res["reason"]
    finally:
        conn.close()


@pytest.mark.parametrize("delete_position", ["head", "middle", "tail", "all"])
def test_deleting_any_event_breaks_verification(tmp_path, delete_position):
    conn = _make_db(tmp_path / f"wp05_delete_{delete_position}.db")
    try:
        ev1 = write_audit_event(
            conn, actor_user_id=None, institution_id="inst-alpha",
            action="ev.one", resource_type="r", resource_id="1", outcome="success",
        )
        ev2 = write_audit_event(
            conn, actor_user_id=None, institution_id="inst-alpha",
            action="ev.two", resource_type="r", resource_id="2", outcome="success",
        )
        ev3 = write_audit_event(
            conn, actor_user_id=None, institution_id="inst-alpha",
            action="ev.three", resource_type="r", resource_id="3", outcome="success",
        )
        conn.commit()

        assert verify_audit_log_chain(conn, institution_id="inst-alpha")["is_valid"] is True

        conn.execute("DROP TRIGGER IF EXISTS audit_events_no_delete")
        if delete_position == "head":
            conn.execute("DELETE FROM audit_events WHERE event_id=?", (ev1,))
        elif delete_position == "middle":
            conn.execute("DELETE FROM audit_events WHERE event_id=?", (ev2,))
        elif delete_position == "tail":
            conn.execute("DELETE FROM audit_events WHERE event_id=?", (ev3,))
        else:
            conn.execute("DELETE FROM audit_events WHERE institution_id='inst-alpha'")
        conn.commit()

        # Both single-tenant and global verification MUST fail closed
        tenant_res = verify_audit_log_chain(conn, institution_id="inst-alpha")
        assert tenant_res["is_valid"] is False
        global_res = verify_audit_log_chain(conn)
        assert global_res["is_valid"] is False
    finally:
        conn.close()


def test_unhashed_event_insertion_fails_verification_and_api(tmp_path, monkeypatch):
    db_path = tmp_path / "wp05_unhashed.db"
    monkeypatch.setattr(main, "DB_PATH", db_path)
    monkeypatch.setattr(enterprise_routes, "DB_PATH", db_path)
    monkeypatch.setattr(auth_routes, "DB_PATH", db_path)
    monkeypatch.setattr(main, "APP_ENV", "development")
    monkeypatch.delenv("AUDIT_SIGNING_SECRET", raising=False)
    monkeypatch.delenv("AUDIT_SIGNING_KEY_FILE", raising=False)

    conn = _make_db(db_path)
    try:
        admin_id = create_user(
            conn,
            email="admin@bestie.org",
            display_name="Platform Admin",
            password="StrongTestPassword!2026",
            role="platform_admin",
            institution_id=None,
        )
        admin_token = issue_session(conn, admin_id)
        write_audit_event(
            conn,
            actor_user_id=admin_id,
            institution_id="inst-alpha",
            action="legit.event",
            resource_type="session",
            resource_id="1",
            outcome="success",
        )
        conn.commit()

        assert verify_audit_log_chain(conn)["is_valid"] is True

        # Insert an unhashed event into inst-beta (a tenant with NO hashed rows at all!)
        conn.execute(
            """INSERT INTO audit_events(
                event_id, actor_user_id, institution_id, action, resource_type,
                resource_id, outcome, metadata_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                "rogue-unhashed-01",
                None,
                "inst-beta",
                "rogue.bypass",
                "session",
                "99",
                "success",
                "{}",
                "2026-12-18T12:00:00+00:00",
            ),
        )
        conn.commit()

        # Global verifier MUST NOT ignore inst-beta merely because event_hash IS NULL!
        global_res = verify_audit_log_chain(conn)
        assert global_res["is_valid"] is False
        assert global_res["broken_at_event_id"] == "rogue-unhashed-01"
        assert "Unhashed" in global_res["reason"]

        # Single-tenant verifier MUST ALSO fail closed!
        beta_res = verify_audit_log_chain(conn, institution_id="inst-beta")
        assert beta_res["is_valid"] is False
        assert beta_res["broken_at_event_id"] == "rogue-unhashed-01"
    finally:
        conn.close()

    # Verify HTTP endpoint exposes the verification failure cleanly
    client = TestClient(main.app)
    resp = client.get("/api/audit/verify-chain", headers={"Authorization": f"Bearer {admin_token}"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["is_valid"] is False
    assert body["broken_at_event_id"] == "rogue-unhashed-01"


def test_reordered_events_break_verification(tmp_path):
    conn = _make_db(tmp_path / "wp05_reorder.db")
    try:
        ev1 = write_audit_event(
            conn, actor_user_id=None, institution_id="inst-alpha",
            action="step.one", resource_type="r", resource_id="1", outcome="success",
        )
        ev2 = write_audit_event(
            conn, actor_user_id=None, institution_id="inst-alpha",
            action="step.two", resource_type="r", resource_id="2", outcome="success",
        )
        conn.commit()

        row1 = dict(conn.execute("SELECT * FROM audit_events WHERE event_id=?", (ev1,)).fetchone())
        row2 = dict(conn.execute("SELECT * FROM audit_events WHERE event_id=?", (ev2,)).fetchone())

        # Re-insert in reverse order (ev2 at rowid 1, ev1 at rowid 2)
        conn.execute("DROP TRIGGER IF EXISTS audit_events_no_delete")
        conn.execute("DELETE FROM audit_events WHERE institution_id='inst-alpha'")
        cols = list(row1.keys())
        placeholders = ",".join("?" for _ in cols)
        insert_sql = f"INSERT INTO audit_events({','.join(cols)}) VALUES ({placeholders})"
        conn.execute(insert_sql, [row2[c] for c in cols])
        conn.execute(insert_sql, [row1[c] for c in cols])
        conn.commit()

        res = verify_audit_log_chain(conn, institution_id="inst-alpha")
        assert res["is_valid"] is False
        assert res["broken_at_event_id"] == ev2
        assert "reordered" in res["reason"].lower() or "chain_seq" in res["reason"]
    finally:
        conn.close()


def test_external_signing_key_separation_hmac_and_downgrade_protection(tmp_path, monkeypatch):
    db_path = tmp_path / "wp05_hmac.db"
    secret_value = "ext-kms-audit-secret-2026-super-strong"
    monkeypatch.setenv("AUDIT_SIGNING_SECRET", secret_value)
    monkeypatch.delenv("AUDIT_SIGNING_KEY_FILE", raising=False)

    conn = _make_db(db_path)
    try:
        ev1 = write_audit_event(
            conn,
            actor_user_id=None,
            institution_id="inst-alpha",
            action="auth.keyed_event",
            resource_type="session",
            resource_id="k1",
            outcome="success",
            metadata_json='{"k":"v"}',
        )
        ev2 = write_departmental_audit(
            conn,
            actor_user_id=None,
            institution_id="inst-alpha",
            department="pharmacy",
            action="rx.dispense",
            resource_type="prescription",
            resource_id="rx-77",
            outcome="success",
        )
        conn.commit()

        # Verify HMAC algorithm used and secret is NOT stored anywhere in SQLite
        row1 = conn.execute("SELECT * FROM audit_events WHERE event_id=?", (ev1,)).fetchone()
        assert row1["hash_algorithm"] == ALG_HMAC_SHA256
        raw_db_bytes = db_path.read_bytes()
        assert secret_value.encode("utf-8") not in raw_db_bytes

        # Valid verification with matching external secret
        ok_res = verify_audit_log_chain(conn, institution_id="inst-alpha")
        assert ok_res["is_valid"] is True
        assert ok_res["verified_events_count"] == 2
        assert ok_res["external_key_configured"] is True
        assert ok_res["signing_mode"] == "hmac-sha256-external-key"

        # Verification MUST FAIL with wrong secret
        monkeypatch.setenv("AUDIT_SIGNING_SECRET", "wrong-secret-key")
        wrong_res = verify_audit_log_chain(conn, institution_id="inst-alpha")
        assert wrong_res["is_valid"] is False
        assert wrong_res["broken_at_event_id"] == ev1

        # Verification MUST FAIL when secret is unset
        monkeypatch.delenv("AUDIT_SIGNING_SECRET", raising=False)
        missing_res = verify_audit_log_chain(conn, institution_id="inst-alpha")
        assert missing_res["is_valid"] is False
        assert missing_res["broken_at_event_id"] == ev1

        # Restore secret via external key file (AUDIT_SIGNING_KEY_FILE)
        key_file = tmp_path / "audit_hmac.key"
        key_file.write_text(secret_value + "\n", encoding="utf-8")
        monkeypatch.setenv("AUDIT_SIGNING_KEY_FILE", str(key_file))
        file_res = verify_audit_log_chain(conn, institution_id="inst-alpha")
        assert file_res["is_valid"] is True

        # Downgrade attack: rewrite ev2 as unkeyed sha256-v1 with valid sha256 digest -> MUST FAIL!
        r2 = dict(conn.execute("SELECT * FROM audit_events WHERE event_id=?", (ev2,)).fetchone())
        forged_unkeyed_hash = compute_canonical_audit_hash(
            previous_event_hash=r2["previous_event_hash"],
            chain_seq=r2["chain_seq"],
            event_id=r2["event_id"],
            created_at=r2["created_at"],
            actor_user_id=r2["actor_user_id"],
            actor_role=r2["actor_role"],
            institution_id=r2["institution_id"],
            tenant_key=r2["tenant_key"],
            department=r2["department"],
            session_id=r2["session_id"],
            client_ip=r2["client_ip"],
            action=r2["action"],
            resource_type=r2["resource_type"],
            resource_id=r2["resource_id"],
            outcome=r2["outcome"],
            metadata_json=r2["metadata_json"],
            hash_algorithm=ALG_SHA256,
            signing_key=None,
        )
        conn.execute("DROP TRIGGER IF EXISTS audit_events_no_update")
        conn.execute(
            "UPDATE audit_events SET hash_algorithm=?, event_hash=? WHERE event_id=?",
            (ALG_SHA256, forged_unkeyed_hash, ev2),
        )
        conn.commit()
        downgrade_res = verify_audit_log_chain(conn, institution_id="inst-alpha")
        assert downgrade_res["is_valid"] is False
        assert downgrade_res["broken_at_event_id"] == ev2
    finally:
        conn.close()


def test_concurrent_audit_writes_produce_consistent_verifiable_chain(tmp_path, monkeypatch):
    monkeypatch.delenv("AUDIT_SIGNING_SECRET", raising=False)
    monkeypatch.delenv("AUDIT_SIGNING_KEY_FILE", raising=False)
    db_path = tmp_path / "wp05_concurrent.db"

    init_conn = _make_db(db_path)
    init_conn.execute("PRAGMA journal_mode=WAL")
    init_conn.commit()
    init_conn.close()

    total_writes = 24

    def _worker(idx: int) -> str:
        c = sqlite3.connect(db_path, timeout=20)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys=ON")
        try:
            if idx % 2 == 0:
                ev_id = write_audit_event(
                    c,
                    actor_user_id=None,
                    institution_id="inst-alpha",
                    action=f"concurrent.identity_{idx}",
                    resource_type="session",
                    resource_id=str(idx),
                    outcome="success",
                    metadata_json=json.dumps({"worker": idx}),
                )
            else:
                ev_id = write_departmental_audit(
                    c,
                    actor_user_id=None,
                    actor_role="nurse",
                    institution_id="inst-alpha",
                    department="ward",
                    session_id=idx,
                    action=f"concurrent.dept_{idx}",
                    resource_type="session",
                    resource_id=str(idx),
                    outcome="success",
                    metadata={"worker": idx},
                )
            c.commit()
            return ev_id
        finally:
            c.close()

    with ThreadPoolExecutor(max_workers=8) as pool:
        event_ids = list(pool.map(_worker, range(total_writes)))

    assert len(set(event_ids)) == total_writes

    verify_conn = sqlite3.connect(db_path, timeout=20)
    verify_conn.row_factory = sqlite3.Row
    try:
        res = verify_audit_log_chain(verify_conn, institution_id="inst-alpha")
        assert res["is_valid"] is True, res
        assert res["verified_events_count"] == total_writes
        assert res["chain_head_seq"] == total_writes
        assert res["status"] == "cryptographically_verified"

        seqs = [
            r["chain_seq"]
            for r in verify_conn.execute(
                "SELECT chain_seq FROM audit_events WHERE institution_id='inst-alpha' ORDER BY rowid ASC"
            ).fetchall()
        ]
        assert seqs == list(range(1, total_writes + 1))
    finally:
        verify_conn.close()
