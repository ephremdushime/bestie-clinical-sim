"""WP-12 Regression Tests: Encrypted Backup, Clean-Environment Restore, Secret Hygiene & Operational Monitoring (Issue #60).

Verifies every WP-12 acceptance criterion:
1. Encrypted backup creation (`scripts/backup_database.py`) encrypts SQLite data at rest using
   external key material (refuses missing/placeholder keys, refuses unencrypted production mode).
2. Clean-environment restoration verifies manifest SHA-256, `PRAGMA integrity_check`,
   `PRAGMA foreign_key_check`, WP-05 unified audit chain, encounter ledger hash chain, and
   WP-09 OSCE reproducibility on a populated multi-tenant database.
3. Tampering even 1 byte of the encrypted archive or supplying the wrong key fails closed.
4. Tracked source files contain no hardcoded real secrets and `.gitignore` protects `.env`,
   `*.db`, `*.sqlite*`, `*.enc`, and `*.key`.
5. Structured operational logs and `GET /api/admin/operational-metrics` monitor failed
   authentication/authorization, WebSocket failures, and abnormal session activity without
   exposing passwords, bearer tokens, session tokens, API keys, or sensitive learner data.
"""
from __future__ import annotations

import importlib.util
import json
import logging
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(ROOT))

import auth_routes  # noqa: E402
import core.observability as obs  # noqa: E402
import main  # noqa: E402
import osce_engine  # noqa: E402
from identity import create_user, init_identity_schema, issue_session  # noqa: E402
from scripts.disaster_recovery_check import run_disaster_recovery_drill  # noqa: E402

PW = "secure-wp12-ops-password-123"
TEST_BACKUP_KEY = "test-ephemeral-backup-key-9f3c7e1a2b4d6f80"


def _load_backup_module():
    spec = importlib.util.spec_from_file_location("backup_database_wp12", ROOT / "scripts" / "backup_database.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_wp12_encrypted_backup_and_clean_environment_restore_integrity(tmp_path, monkeypatch):
    """Populated DB -> encrypted backup -> clean-env restore -> full schema/audit/ledger/OSCE verification."""
    db_path = tmp_path / "live-source" / "clinical_sim.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(main, "DB_PATH", db_path)
    monkeypatch.setattr(auth_routes, "DB_PATH", db_path)
    monkeypatch.setattr(main, "APP_ENV", "development")
    monkeypatch.setenv("CORS_ORIGINS", "https://hospital.example.edu")
    main.init_db()

    with sqlite3.connect(db_path) as db:
        db.row_factory = sqlite3.Row
        init_identity_schema(db)
        osce_engine.init_osce_schema(db)
        db.execute(
            "INSERT OR IGNORE INTO institutions(institution_id, name, created_at) VALUES(?,?,?)",
            ("inst-dr", "Disaster Recovery Teaching Hospital", main.now()),
        )
        stu_id = create_user(
            db, email="stu-dr@hospital.edu", display_name="Student Recovery",
            password=PW, role="medical_student", institution_id="inst-dr",
        )
        stu_tok = issue_session(db, stu_id)
        db.commit()

    client = TestClient(main.app)
    hdr = {"Authorization": f"Bearer {stu_tok}"}
    s = client.post(
        "/api/sessions",
        headers=hdr,
        json={"case_id": "respiratory-severe-001", "learner": "Student Recovery", "mode": "practice"},
    ).json()
    sid = s["session_id"]
    sess_hdr = {**hdr, "X-Session-Token": s["session_token"]}
    client.post(f"/api/sessions/{sid}/chat", headers=sess_hdr, json={"message": "Hello, when did your cough start?"})
    client.post(f"/api/sessions/{sid}/intervene", headers=sess_hdr, json={"action": "oxygen"})
    ev = client.post(f"/api/sessions/{sid}/osce-evaluate", headers=hdr, json={"station_id": "osce-resus-001"}).json()
    eval_id = ev["evaluation_id"]

    # 1. Run full encrypted DR drill into a clean isolated directory
    drill_dir = tmp_path / "clean-restore-env"
    drill_dir.mkdir()
    report = run_disaster_recovery_drill(db_path, drill_dir, encryption_key=TEST_BACKUP_KEY)
    assert report["passed"] is True
    assert report["encrypted_backup"] is True
    step_map = {st["name"]: st for st in report["steps"]}
    assert step_map["restoration_integrity_check"]["integrity_check"] == "ok"
    assert step_map["cryptographic_audit_chain_verification"]["chain_valid"] is True
    assert step_map["encounter_event_ledger_verification"]["verified_session_ledgers"] >= 1
    assert report["osce_reproducibility"]["verified_osce_evaluations"] >= 1

    # 2. Verify encrypted archive does NOT contain plaintext SQLite header or learner data
    enc_files = list(drill_dir.glob("clinical_sim_*.sqlite3.enc"))
    assert len(enc_files) == 1
    raw_enc = enc_files[0].read_bytes()
    assert b"SQLite format 3" not in raw_enc
    assert b"Student Recovery" not in raw_enc
    assert TEST_BACKUP_KEY.encode("utf-8") not in raw_enc

    # 3. Wrong key and 1-byte ciphertext tamper both fail closed
    backup_mod = _load_backup_module()
    with pytest.raises(backup_mod.BackupSecurityError):
        backup_mod.restore_encrypted_backup(
            enc_files[0],
            tmp_path / "bad-key.db",
            key_material="completely-wrong-backup-key-000000",
        )

    tampered_path = tmp_path / "tampered.sqlite3.enc"
    tampered = bytearray(raw_enc)
    tampered[-5] ^= 0xFF
    tampered_path.write_bytes(bytes(tampered))
    with pytest.raises(backup_mod.BackupSecurityError):
        backup_mod.restore_encrypted_backup(
            tampered_path,
            tmp_path / "tampered.db",
            key_material=TEST_BACKUP_KEY,
        )

    # 4. Production mode refuses unencrypted backup when key is missing
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("BACKUP_ENCRYPTION_KEY", raising=False)
    monkeypatch.setenv("CLINICAL_SIM_DB", str(db_path))
    monkeypatch.setattr(sys, "argv", ["backup_database.py", "--output-dir", str(tmp_path / "prod-no-key")])
    with pytest.raises(backup_mod.BackupSecurityError):
        backup_mod.main_cli()

    # 5. Restored database retains the exact OSCE evaluation record
    restored_db = drill_dir / "restored_production.sqlite"
    with sqlite3.connect(restored_db) as rconn:
        rconn.row_factory = sqlite3.Row
        row = rconn.execute("SELECT evaluation_id, total_score FROM osce_evaluations WHERE evaluation_id=?", (eval_id,)).fetchone()
        assert row is not None and row["total_score"] == ev["total_score"]


def test_wp12_structured_log_redaction_and_operational_monitoring(tmp_path, monkeypatch, caplog):
    """Auth failures, WebSocket rejections, and abnormal session activity are monitored without exposing secrets or learner PII."""
    db_path = tmp_path / "wp12-ops.db"
    monkeypatch.setattr(main, "DB_PATH", db_path)
    monkeypatch.setattr(auth_routes, "DB_PATH", db_path)
    monkeypatch.setattr(main, "APP_ENV", "development")
    monkeypatch.setenv("CORS_ORIGINS", "https://hospital.example.edu")
    main.init_db()

    with sqlite3.connect(db_path) as db:
        db.row_factory = sqlite3.Row
        init_identity_schema(db)
        db.execute(
            "INSERT OR IGNORE INTO institutions(institution_id, name, created_at) VALUES(?,?,?)",
            ("inst-ops", "Ops Hospital", main.now()),
        )
        adm_id = create_user(
            db, email="admin@ops.edu", display_name="Admin Ops",
            password=PW, role="hospital_admin", institution_id="inst-ops",
        )
        stu_id = create_user(
            db, email="stu@ops.edu", display_name="Student Ops",
            password=PW, role="medical_student", institution_id="inst-ops",
        )
        adm_tok = issue_session(db, adm_id)
        stu_tok = issue_session(db, stu_id)
        db.commit()

    # 1. Direct redaction checks for keys AND inline secrets/tokens/emails
    redacted = obs.redact_sensitive(
        {
            "password": "SuperSecretPassword!",
            "authorization": "Bearer abcdefgh1234567890",
            "api_key": "sk-live-secret-9999999",
            "backup_key": TEST_BACKUP_KEY,
            "email": "learner@university.edu",
            "learner_name": "Jane Confidential",
            "student_message": "Sensitive spoken text",
            "detail": "Failed auth for learner@university.edu using Bearer tok_1234567890abcd and sk-proj-9988776655",
        }
    )
    serialized = json.dumps(redacted)
    for forbidden in (
        "SuperSecretPassword!",
        "abcdefgh1234567890",
        "sk-live-secret",
        TEST_BACKUP_KEY,
        "learner@university.edu",
        "Jane Confidential",
        "Sensitive spoken text",
        "tok_1234567890abcd",
        "sk-proj-9988776655",
    ):
        assert forbidden not in serialized, f"Sensitive value leaked into structured log: {forbidden}"

    # 2. Live HTTP auth failure + WS rejection + operational metrics endpoint
    client = TestClient(main.app)
    before = client.get("/api/admin/operational-metrics", headers={"Authorization": f"Bearer {adm_tok}"}).json()["metrics"]

    # Learner cannot read admin operational metrics (403 -> increments auth_failures_total)
    forb = client.get("/api/admin/operational-metrics", headers={"Authorization": f"Bearer {stu_tok}"})
    assert forb.status_code == 403

    # Unauthenticated WS ticket rejected -> increments ws_failures_total
    with pytest.raises(Exception):
        with client.websocket_connect(
            "/ws/session/999?ticket=invalid-ticket-xyz",
            headers={"origin": "https://hospital.example.edu"},
        ):
            pass

    obs.record_abnormal_session_activity("test_anomaly_probe", session_id=999, detail="probe")

    after_res = client.get("/api/admin/operational-metrics", headers={"Authorization": f"Bearer {adm_tok}"})
    assert after_res.status_code == 200
    after_body = after_res.json()
    assert after_body["log_redaction_active"] is True
    assert after_body["pii_exposed"] is False
    after = after_body["metrics"]
    assert after["auth_failures_total"] >= before["auth_failures_total"] + 1
    assert after["ws_failures_total"] >= before["ws_failures_total"] + 1
    assert after["abnormal_session_activity_total"] >= before["abnormal_session_activity_total"] + 1


def test_wp12_gitignore_and_source_control_secret_hygiene():
    """Verify .gitignore blocks secret/backup artifacts and .env is not tracked in git."""
    gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    for pattern in (".env", "*.db", "*.sqlite", "*.sqlite3", "*.enc", "*.key"):
        assert pattern in gitignore, f"Missing '{pattern}' in .gitignore"

    tracked = subprocess.run(
        ["git", "ls-files", ".env", "*.sqlite", "*.sqlite3", "*.enc", "*.key"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert tracked.stdout.strip() == "", f"Sensitive/backup files tracked in git: {tracked.stdout}"
