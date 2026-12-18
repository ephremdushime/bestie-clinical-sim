"""WP-06 regression tests: Strict Cross-Institution Hospital Data Isolation.

Verifies every WP-06 acceptance criterion:
  1. Institution A cannot see Institution B's patients, beds, prescriptions,
     investigation orders, clinical notes, triage records, handovers, transfers,
     or hospital communications.
  2. Institution A allocating/occupying/discharging a bed (e.g. ICU-01) or triaging/admitting
     a starter patient does NOT mutate or leak into Institution B's beds or patients.
  3. Null-tenant records are never exposed as shared clinical records; database NOT NULL
     and FOREIGN KEY constraints block inserting null-tenant beds/patients.
  4. Demonstration fixtures live in hospital_demo_fixtures separately from operational tables.
  5. Users cannot supply/modify institution_id in query params or JSON bodies to access or
     mutate another institution (rejected with HTTP 403 and audited).
  6. Cross-institution target_bed_id hijacking and cross-institution session_id references
     in hospital communications are blocked.
  7. Reversible migration (upgrade) and rollback procedures quarantine and restore legacy
     unassigned rows without data loss.
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))

import auth_routes
import main
from hospital_workflows import (
    get_hospital_overview,
    init_hospital_schema,
    migrate_hospital_tenant_isolation,
    rollback_hospital_tenant_isolation,
    seed_institution_hospital_records,
)
from identity import create_user, init_identity_schema, issue_session

PW = "StrongTenantIsolationPw!2026"


def _setup_two_hospitals(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_path = tmp_path / "wp06_isolation.db"
    monkeypatch.setattr(main, "DB_PATH", db_path)
    monkeypatch.setattr(auth_routes, "DB_PATH", db_path)
    monkeypatch.setattr(main, "APP_ENV", "production")
    monkeypatch.setenv("CORS_ORIGINS", "https://sim.example.org")
    monkeypatch.setattr(main, "validate_production_configuration", lambda: None)

    main.init_db()
    main.ensure_version_snapshots()

    tokens: dict[str, dict[str, str]] = {}
    with sqlite3.connect(db_path) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        init_identity_schema(db)
        init_hospital_schema(db, main.CASES)
        db.execute(
            "INSERT OR IGNORE INTO institutions(institution_id, name, created_at) VALUES(?,?,?)",
            ("inst-alpha", "Alpha Teaching Hospital", main.now()),
        )
        db.execute(
            "INSERT OR IGNORE INTO institutions(institution_id, name, created_at) VALUES(?,?,?)",
            ("inst-beta", "Beta Referral Hospital", main.now()),
        )
        users = [
            ("doc_a", "doc.a@alpha.edu", "Dr Alpha", "doctor", "inst-alpha"),
            ("doc_b", "doc.b@beta.edu", "Dr Beta", "doctor", "inst-beta"),
            ("pharm_a", "pharm.a@alpha.edu", "Pharm Alpha", "pharmacist", "inst-alpha"),
            ("pharm_b", "pharm.b@beta.edu", "Pharm Beta", "pharmacist", "inst-beta"),
            ("lab_a", "lab.a@alpha.edu", "Lab Alpha", "lab_scientist", "inst-alpha"),
            ("lab_b", "lab.b@beta.edu", "Lab Beta", "lab_scientist", "inst-beta"),
            ("admin_a", "admin.a@alpha.edu", "Admin Alpha", "hospital_admin", "inst-alpha"),
            ("admin_b", "admin.b@beta.edu", "Admin Beta", "hospital_admin", "inst-beta"),
        ]
        for key, email, name, role, inst in users:
            uid = create_user(db, email=email, display_name=name, password=PW, role=role, institution_id=inst)
            tokens[key] = {"Authorization": f"Bearer {issue_session(db, uid)}"}
        db.commit()

    return db_path, tokens


def test_beds_patients_prescriptions_handovers_and_comms_strictly_isolated(tmp_path, monkeypatch):
    db_path, tok = _setup_two_hospitals(tmp_path, monkeypatch)

    with TestClient(main.app) as client:
        # 1. Both institutions get their own isolated seeded beds (each has its own ICU-01)
        beds_a = client.get("/api/hospital/beds", headers=tok["doc_a"]).json()["beds"]
        beds_b = client.get("/api/hospital/beds", headers=tok["doc_b"]).json()["beds"]
        assert len(beds_a) >= 14 and len(beds_b) >= 14
        assert all(b["institution_id"] == "inst-alpha" for b in beds_a)
        assert all(b["institution_id"] == "inst-beta" for b in beds_b)

        # Add a custom private bed exclusively inside Institution B
        with sqlite3.connect(db_path) as db:
            db.execute(
                """INSERT INTO hospital_beds(
                     bed_id,institution_id,department_id,department_name,label,status,updated_at
                   ) VALUES('BETA-PRIV-99','inst-beta','icu','Intensive Care Unit','Beta Private Bed','available',?)""",
                (main.now(),),
            )
            db.commit()

        # 2. Register institution-specific patients; each tenant sees ONLY its own patients
        reg_a = client.post(
            "/api/hospital/patients",
            headers=tok["doc_a"],
            json={
                "full_name": "Alpha Exclusive Patient",
                "age": 54,
                "sex": "adult woman",
                "case_id": "respiratory-severe-001",
                "chief_complaint": "Severe dyspnoea at Alpha",
                "triage_priority": "P1 - Immediate (Red)",
                "department": "resus",
            },
        )
        assert reg_a.status_code == 200
        assert reg_a.json()["patient"]["institution_id"] == "inst-alpha"

        reg_b = client.post(
            "/api/hospital/patients",
            headers=tok["doc_b"],
            json={
                "full_name": "Beta Exclusive Patient",
                "age": 37,
                "sex": "adult man",
                "case_id": "malaria-001",
                "chief_complaint": "High fever at Beta",
                "triage_priority": "P2 - Very Urgent (Orange)",
                "department": "resus",
            },
        )
        assert reg_b.status_code == 200
        assert reg_b.json()["patient"]["institution_id"] == "inst-beta"

        pts_a = client.get("/api/hospital/patients", headers=tok["doc_a"]).json()["patients"]
        pts_b = client.get("/api/hospital/patients", headers=tok["doc_b"]).json()["patients"]
        assert all(p["institution_id"] == "inst-alpha" for p in pts_a)
        assert all(p["institution_id"] == "inst-beta" for p in pts_b)
        assert any(p["full_name"] == "Alpha Exclusive Patient" for p in pts_a)
        assert all(p["full_name"] != "Beta Exclusive Patient" for p in pts_a)
        assert any(p["full_name"] == "Beta Exclusive Patient" for p in pts_b)
        assert all(p["full_name"] != "Alpha Exclusive Patient" for p in pts_b)

        # 3. Dr Alpha runs a full encounter: triage, lab, prescription, SBAR handover -> occupies Alpha ICU-01
        s_a = client.post(
            "/api/sessions",
            headers=tok["doc_a"],
            json={"learner": "Dr Alpha", "case_id": "respiratory-severe-001", "mode": "practice"},
        ).json()
        sid_a = s_a["session_id"]

        assert client.post(
            f"/api/sessions/{sid_a}/triage",
            headers=tok["doc_a"],
            json={
                "priority_level": "P1 - Immediate (Red)",
                "chief_complaint": "Severe hypoxia",
                "nursing_note": "Immediate resus bay priority",
            },
        ).status_code == 200
        assert client.post(
            f"/api/sessions/{sid_a}/intervene",
            headers=tok["doc_a"],
            json={"action": "oxygen"},
        ).status_code == 200
        inv_a = client.post(
            f"/api/sessions/{sid_a}/investigations",
            headers=tok["doc_a"],
            json={"test_id": "fbc", "indication": "Suspected severe CAP"},
        )
        assert inv_a.status_code == 200
        order_id_a = inv_a.json()["order_id"]

        rx_a = client.post(
            f"/api/sessions/{sid_a}/prescriptions",
            headers=tok["doc_a"],
            json={"med_id": "iv-ceftriaxone", "indication": "Severe CAP", "auto_administer": False},
        )
        assert rx_a.status_code == 200
        rx_id_a = rx_a.json()["prescription_id"]

        # Attempt to hijack Institution B's private bed via handover -> MUST BE BLOCKED (422)
        hijack_ho = client.post(
            f"/api/sessions/{sid_a}/handover",
            headers=tok["doc_a"],
            json={
                "from_department": "resus",
                "to_department": "icu",
                "recipient_role": "ai_senior_doctor",
                "situation": "Severe pneumonia requiring ICU",
                "background": "4 days cough and fever",
                "assessment": "SpO2 improving on oxygen",
                "recommendation": "Transfer to ICU bed",
                "disposition_action": "transfer",
                "target_bed_id": "BETA-PRIV-99",
            },
        )
        assert hijack_ho.status_code == 422
        assert "does not exist in your institution" in hijack_ho.json()["detail"].lower()

        # Attempt to hijack Institution B's private bed via transfer -> MUST BE BLOCKED (422)
        hijack_trf = client.post(
            f"/api/sessions/{sid_a}/transfers",
            headers=tok["doc_a"],
            json={
                "to_department": "icu",
                "reason_for_transfer": "Step up care to intensive care",
                "target_bed_id": "BETA-PRIV-99",
                "sbar": {
                    "situation": "48M severe pneumonia",
                    "background": "4 days fever and cough",
                    "assessment": "Hypoxaemic on O2",
                    "recommendation": "ICU monitoring",
                },
            },
        )
        assert hijack_trf.status_code == 422
        assert "does not exist in your institution" in hijack_trf.json()["detail"].lower()

        # Valid handover in Institution A occupies Alpha's ICU-01 ONLY
        ok_ho = client.post(
            f"/api/sessions/{sid_a}/handover",
            headers=tok["doc_a"],
            json={
                "from_department": "resus",
                "to_department": "icu",
                "recipient_role": "ai_senior_doctor",
                "situation": "48M severe pneumonia stabilized in resus",
                "background": "Penicillin allergy, 4d productive cough",
                "assessment": "Responding to O2 and IV ceftriaxone",
                "recommendation": "Admit to ICU for close monitoring",
                "disposition_action": "transfer",
            },
        )
        assert ok_ho.status_code == 200
        assert ok_ho.json()["allocated_bed"] == "ICU-01"

        # Verify Institution A's ICU-01 is occupied by sid_a, while Institution B's ICU-01 is STILL available!
        beds_a_after = {b["bed_id"]: b for b in client.get("/api/hospital/beds", headers=tok["doc_a"]).json()["beds"]}
        beds_b_after = {b["bed_id"]: b for b in client.get("/api/hospital/beds", headers=tok["doc_b"]).json()["beds"]}
        assert beds_a_after["ICU-01"]["status"] == "occupied"
        assert beds_a_after["ICU-01"]["session_id"] == sid_a
        assert beds_b_after["ICU-01"]["status"] == "available"
        assert beds_b_after["ICU-01"]["session_id"] is None
        assert "BETA-PRIV-99" not in beds_a_after

        # Verify Institution B's hospital overview shows ZERO of Alpha's prescriptions/handovers/sessions
        ov_a = client.get("/api/hospital/overview", headers=tok["doc_a"]).json()
        ov_b = client.get("/api/hospital/overview", headers=tok["doc_b"]).json()
        assert ov_a["metrics"]["prescriptions_total"] == 1
        assert ov_a["metrics"]["completed_handovers"] == 1
        assert ov_b["metrics"]["prescriptions_total"] == 0
        assert ov_b["metrics"]["completed_handovers"] == 0
        assert all(p["institution_id"] == "inst-beta" for p in ov_b["patients"])
        assert all(b["institution_id"] == "inst-beta" for b in ov_b["beds"])

        # 4. Specialist queues isolated: Lab B & Pharm B cannot see or process Alpha's orders/prescriptions
        lab_q_a = client.get("/api/hospital/queue/investigations", headers=tok["lab_a"]).json()["orders"]
        lab_q_b = client.get("/api/hospital/queue/investigations", headers=tok["lab_b"]).json()["orders"]
        assert any(o["order_id"] == order_id_a for o in lab_q_a)
        assert all(o["order_id"] != order_id_a for o in lab_q_b)
        assert client.post(
            f"/api/hospital/queue/investigations/{order_id_a}/process",
            headers=tok["lab_b"],
            json={"interpretation": "Cross-tenant tamper"},
        ).status_code == 404

        pharm_q_a = client.get("/api/hospital/queue/prescriptions", headers=tok["pharm_a"]).json()["prescriptions"]
        pharm_q_b = client.get("/api/hospital/queue/prescriptions", headers=tok["pharm_b"]).json()["prescriptions"]
        assert any(r["prescription_id"] == rx_id_a for r in pharm_q_a)
        assert all(r["prescription_id"] != rx_id_a for r in pharm_q_b)
        assert client.post(
            f"/api/hospital/queue/prescriptions/{rx_id_a}/verify",
            headers=tok["pharm_b"],
            json={"action": "verify", "pharmacist_note": "Cross-tenant verify"},
        ).status_code == 404

        # 5. Hospital communications isolated & cross-tenant session_id reference blocked
        assert client.post(
            "/api/hospital/communications",
            headers=tok["doc_a"],
            json={"session_id": sid_a, "channel": "emergency_team", "priority": "urgent", "content": "Alpha resus alert"},
        ).status_code == 200
        comms_b = client.get("/api/hospital/communications", headers=tok["doc_b"]).json()["messages"]
        assert all("Alpha resus alert" not in m["content"] for m in comms_b)

        cross_comm = client.post(
            "/api/hospital/communications",
            headers=tok["doc_b"],
            json={"session_id": sid_a, "channel": "emergency_team", "priority": "normal", "content": "Spoofed session link"},
        )
        assert cross_comm.status_code == 403


def test_request_institution_id_spoofing_rejected_with_403_and_audited(tmp_path, monkeypatch):
    db_path, tok = _setup_two_hospitals(tmp_path, monkeypatch)

    with TestClient(main.app) as client:
        # Query-string spoofing on read endpoints -> 403
        for path in (
            "/api/hospital/overview?institution_id=inst-beta",
            "/api/hospital/dashboard?institution_id=inst-beta",
            "/api/hospital/patients?institution_id=inst-beta",
            "/api/hospital/beds?institution_id=inst-beta",
            "/api/hospital/departments?institution_id=inst-beta",
            "/api/hospital/communications?institution_id=inst-beta",
        ):
            r = client.get(path, headers=tok["admin_a"])
            assert r.status_code == 403, f"Expected 403 on {path}, got {r.status_code}"

        assert client.get(
            "/api/hospital/queue/investigations?institution_id=inst-beta",
            headers=tok["lab_a"],
        ).status_code == 403
        assert client.get(
            "/api/hospital/queue/prescriptions?institution_id=inst-beta",
            headers=tok["pharm_a"],
        ).status_code == 403

        # JSON body spoofing on write endpoints -> 403
        assert client.post(
            "/api/hospital/patients",
            headers=tok["doc_a"],
            json={
                "full_name": "Spoofed Tenant Patient",
                "age": 40,
                "sex": "adult man",
                "case_id": "respiratory-severe-001",
                "chief_complaint": "Spoofing attempt",
                "institution_id": "inst-beta",
            },
        ).status_code == 403

        assert client.post(
            "/api/hospital/communications",
            headers=tok["doc_a"],
            json={"content": "Cross-tenant broadcast", "institution_id": "inst-beta"},
        ).status_code == 403

        # Confirm cross-tenant override attempts were recorded in audit_events
        with sqlite3.connect(db_path) as db:
            count = db.execute(
                "SELECT COUNT(*) FROM audit_events WHERE action='hospital.cross_tenant_override_denied' AND outcome='denied'"
            ).fetchone()[0]
            assert count >= 8


def test_null_tenant_constraints_quarantine_migration_and_rollback(tmp_path):
    db_path = tmp_path / "wp06_legacy_migration.db"
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        init_identity_schema(conn)
        conn.execute(
            "INSERT INTO institutions(institution_id, name, created_at) VALUES('inst-one', 'Hospital One', '2026-01-01T00:00:00+00:00')"
        )
        conn.execute(
            "INSERT INTO institutions(institution_id, name, created_at) VALUES('inst-two', 'Hospital Two', '2026-01-01T00:00:00+00:00')"
        )

        # Simulate legacy pre-WP-06 nullable schema containing shared NULL-tenant rows
        conn.executescript(
            """
            CREATE TABLE hospital_beds (
              bed_id TEXT PRIMARY KEY,
              department_id TEXT NOT NULL,
              department_name TEXT NOT NULL,
              label TEXT NOT NULL,
              status TEXT NOT NULL DEFAULT 'available',
              patient_id TEXT,
              session_id INTEGER,
              case_id TEXT,
              updated_at TEXT NOT NULL,
              institution_id TEXT
            );
            CREATE TABLE hospital_patients (
              patient_id TEXT PRIMARY KEY,
              mrn TEXT NOT NULL UNIQUE,
              full_name TEXT NOT NULL,
              age TEXT NOT NULL,
              sex TEXT NOT NULL,
              phenotype TEXT NOT NULL DEFAULT 'black-male',
              allergies TEXT NOT NULL DEFAULT 'NKDA',
              case_id TEXT NOT NULL,
              chief_complaint TEXT NOT NULL,
              triage_priority TEXT NOT NULL DEFAULT 'P2 - Very Urgent (Orange)',
              current_department TEXT NOT NULL DEFAULT 'resus',
              assigned_bed_id TEXT,
              registration_status TEXT NOT NULL DEFAULT 'registered',
              institution_id TEXT,
              created_at TEXT NOT NULL,
              updated_at TEXT NOT NULL
            );
            INSERT INTO hospital_beds(bed_id,department_id,department_name,label,status,updated_at,institution_id)
              VALUES('LEGACY-NULL-BED','resus','Resus','Legacy Shared Bed','occupied','2026-01-01T00:00:00+00:00',NULL);
            INSERT INTO hospital_beds(bed_id,department_id,department_name,label,status,updated_at,institution_id)
              VALUES('ONE-EXISTING-01','icu','ICU','One Existing Bed','available','2026-01-01T00:00:00+00:00','inst-one');
            INSERT INTO hospital_patients(patient_id,mrn,full_name,age,sex,case_id,chief_complaint,institution_id,created_at,updated_at)
              VALUES('pt-legacy-null','MRN-NULL-01','Legacy Unassigned Patient','50','adult','malaria-001','Fever',NULL,'2026-01-01T00:00:00+00:00','2026-01-01T00:00:00+00:00');
            INSERT INTO hospital_patients(patient_id,mrn,full_name,age,sex,case_id,chief_complaint,institution_id,created_at,updated_at)
              VALUES('pt-one-owned','MRN-ONE-01','Hospital One Patient','42','adult','malaria-001','Fever','inst-one','2026-01-01T00:00:00+00:00','2026-01-01T00:00:00+00:00');
            """
        )
        conn.commit()

        # Run WP-06 upgrade migration
        init_hospital_schema(conn, main.CASES)
        conn.commit()

        # Zero NULL-tenant rows may exist in operational tables
        assert conn.execute("SELECT COUNT(*) FROM hospital_beds WHERE institution_id IS NULL").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM hospital_patients WHERE institution_id IS NULL").fetchone()[0] == 0

        # Legacy NULL-tenant rows are archived in quarantine, NOT exposed in operational overview
        q_count = conn.execute("SELECT COUNT(*) FROM hospital_legacy_unassigned_quarantine").fetchone()[0]
        assert q_count == 2

        ov_one = get_hospital_overview(conn, institution_id="inst-one")
        ov_two = get_hospital_overview(conn, institution_id="inst-two")
        assert all(b["bed_id"] != "LEGACY-NULL-BED" for b in ov_one["beds"])
        assert all(b["bed_id"] != "LEGACY-NULL-BED" for b in ov_two["beds"])
        assert any(b["bed_id"] == "ONE-EXISTING-01" for b in ov_one["beds"])
        assert all(b["bed_id"] != "ONE-EXISTING-01" for b in ov_two["beds"])
        assert all(p["full_name"] != "Legacy Unassigned Patient" for p in ov_one["patients"])
        assert any(p["full_name"] == "Hospital One Patient" for p in ov_one["patients"])
        assert all(p["full_name"] != "Hospital One Patient" for p in ov_two["patients"])

        # Demonstration fixtures stored separately
        assert conn.execute("SELECT COUNT(*) FROM hospital_demo_fixtures WHERE fixture_type='bed'").fetchone()[0] >= 14

        # DB constraints reject inserting NULL-tenant rows directly
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """INSERT INTO hospital_beds(bed_id,institution_id,department_id,department_name,label,status,updated_at)
                   VALUES('BAD-NULL',NULL,'icu','ICU','Bad','available','2026-01-01T00:00:00+00:00')"""
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """INSERT INTO hospital_patients(patient_id,institution_id,mrn,full_name,age,sex,case_id,chief_complaint,created_at,updated_at)
                   VALUES('pt-bad-null',NULL,'MRN-BAD','Bad','30','adult','malaria-001','Fever','2026-01-01T00:00:00+00:00','2026-01-01T00:00:00+00:00')"""
            )
        # DB FK rejects nonexistent institution_id
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """INSERT INTO hospital_beds(bed_id,institution_id,department_id,department_name,label,status,updated_at)
                   VALUES('BAD-FK','nonexistent-inst','icu','ICU','Bad','available','2026-01-01T00:00:00+00:00')"""
            )

        # Rollback procedure restores legacy unassigned records cleanly
        rb = rollback_hospital_tenant_isolation(conn)
        conn.commit()
        assert rb["restored_beds"] == 1
        assert rb["restored_patients"] == 1
        assert conn.execute("SELECT 1 FROM hospital_beds WHERE bed_id='LEGACY-NULL-BED' AND institution_id IS NULL").fetchone() is not None
        assert conn.execute("SELECT 1 FROM hospital_patients WHERE patient_id='pt-legacy-null' AND institution_id IS NULL").fetchone() is not None
    finally:
        conn.close()
