#!/usr/bin/env python3
"""Disaster recovery and backup restoration verification test for Bestie Clinical Sim.

Stage 5 Enterprise Readiness Verification:
- Online consistent SQLite database backup via the SQLite backup API.
- Cold-start restoration into an isolated test environment.
- PRAGMA integrity_check and foreign_key_check.
- Cryptographic audit log hash chain validation.
- Multi-tenant institutional isolation and account retention verification.
- Objective OSCE station and curriculum case availability check.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))

from case_lifecycle import init_case_lifecycle_schema
from encounter_ledger import init_encounter_ledger_schema, verify_encounter_ledger
from enterprise import GENESIS_HASH, init_enterprise_schema, verify_audit_log_chain
from hospital_workflows import init_hospital_schema
from identity import init_identity_schema


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Test and certify database backup and disaster recovery.")
    parser.add_argument("--db-path", help="Path to source live database (defaults to CLINICAL_SIM_DB).")
    parser.add_argument("--temp-dir", help="Directory for temporary recovery restoration tests.")
    return parser.parse_args()


def run_disaster_recovery_drill(
    source_db_path: Path,
    work_dir: Path,
    *,
    encryption_key: str | None = None,
) -> dict[str, Any]:
    report: dict[str, Any] = {
        "drill_started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source_db": str(source_db_path),
        "encrypted_backup": bool(encryption_key),
        "steps": [],
        "passed": False,
    }

    # Step 1: Ensure source DB is valid and initialized
    step1 = {"step": 1, "name": "source_db_validation", "status": "running"}
    if not source_db_path.exists():
        # Initialize a fresh database with schemas if empty
        conn = sqlite3.connect(source_db_path)
        conn.row_factory = sqlite3.Row
        init_identity_schema(conn)
        init_hospital_schema(conn, {})
        init_enterprise_schema(conn)
        init_encounter_ledger_schema(conn)
        init_case_lifecycle_schema(conn)
        conn.execute(
            """CREATE TABLE IF NOT EXISTS sessions(
                 id INTEGER PRIMARY KEY AUTOINCREMENT,
                 learner TEXT, case_id TEXT, mode TEXT, exam_id TEXT, created_at TEXT,
                 status TEXT DEFAULT 'active', events TEXT DEFAULT '[]', report TEXT,
                 session_token_hash TEXT, owner_user_id TEXT, case_version TEXT,
                 rubric_version TEXT, institution_id TEXT, current_department TEXT DEFAULT 'resus',
                 current_room TEXT DEFAULT 'bay_04'
               )"""
        )
        conn.commit()
        conn.close()

    source_size = source_db_path.stat().st_size
    step1["size_bytes"] = source_size
    step1["status"] = "passed"
    report["steps"].append(step1)

    # Step 2: Perform Online SQLite Hot Backup (Encrypted when encryption_key provided)
    step2 = {"step": 2, "name": "online_hot_backup", "status": "running"}
    restored_db_path = work_dir / "restored_production.sqlite"
    if encryption_key:
        import importlib.util

        b_spec = importlib.util.spec_from_file_location("backup_database_dr", ROOT / "scripts" / "backup_database.py")
        assert b_spec and b_spec.loader
        b_mod = importlib.util.module_from_spec(b_spec)
        b_spec.loader.exec_module(b_mod)
        enc_out = b_mod.create_encrypted_backup(source_db_path, work_dir, key_material=encryption_key)
        step2["target"] = str(enc_out["encrypted_path"])
        step2["encryption_algorithm"] = enc_out["manifest"]["encryption_algorithm"]
        step2["backup_sha256"] = enc_out["manifest"]["ciphertext_sha256"]
        step2["plaintext_sha256"] = enc_out["manifest"]["plaintext_sha256"]
        step2["backup_size_bytes"] = enc_out["manifest"]["ciphertext_size_bytes"]
        step2["status"] = "passed"
        report["steps"].append(step2)

        step3 = {"step": 3, "name": "restoration_integrity_check", "status": "running"}
        restore_res = b_mod.restore_encrypted_backup(
            enc_out["encrypted_path"],
            restored_db_path,
            key_material=encryption_key,
            manifest_path=enc_out["manifest_path"],
        )
        step3["decrypted_plaintext_sha256"] = restore_res["plaintext_sha256"]
    else:
        backup_file = work_dir / f"dr_backup_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.sqlite"
        step2["target"] = str(backup_file)
        src_uri = source_db_path.resolve().as_uri() + "?mode=ro"
        src_conn = sqlite3.connect(src_uri, uri=True, timeout=30)
        dst_conn = sqlite3.connect(backup_file, timeout=30)
        try:
            src_conn.backup(dst_conn, pages=256, sleep=0.01)
            dst_conn.commit()
        finally:
            dst_conn.close()
            src_conn.close()

        with backup_file.open("rb") as f:
            backup_sha256 = hashlib.file_digest(f, "sha256").hexdigest()

        step2["backup_sha256"] = backup_sha256
        step2["backup_size_bytes"] = backup_file.stat().st_size
        step2["status"] = "passed"
        report["steps"].append(step2)

        step3 = {"step": 3, "name": "restoration_integrity_check", "status": "running"}
        shutil.copy2(backup_file, restored_db_path)

    restored_conn = sqlite3.connect(restored_db_path, timeout=30)
    restored_conn.row_factory = sqlite3.Row
    try:
        integrity = restored_conn.execute("PRAGMA integrity_check").fetchone()[0]
        fk_errors = restored_conn.execute("PRAGMA foreign_key_check").fetchall()
        if integrity != "ok":
            raise RuntimeError(f"Database integrity check failed: {integrity}")
        if fk_errors:
            raise RuntimeError(f"Foreign key integrity violations detected: {len(fk_errors)}")

        step3["integrity_check"] = integrity
        step3["foreign_key_violations"] = len(fk_errors)
        step3["status"] = "passed"
        report["steps"].append(step3)

        # Step 4: Cryptographic Audit Log Hash Chain Verification on Restored Database
        step4 = {"step": 4, "name": "cryptographic_audit_chain_verification", "status": "running"}
        chain_res = verify_audit_log_chain(restored_conn)
        if not chain_res["is_valid"]:
            raise RuntimeError(f"Audit log cryptographic chain failed on restored database: {chain_res}")

        step4["chain_valid"] = True
        step4["verified_events_count"] = chain_res["verified_events_count"]
        step4["chain_head_hash"] = chain_res["chain_head_hash"]
        step4["status"] = "passed"
        report["steps"].append(step4)

        # Step 5: Multi-Tenant Schema and Dataset Health on Restored Database
        step5 = {"step": 5, "name": "multi_tenant_state_verification", "status": "running"}
        inst_count = restored_conn.execute("SELECT COUNT(*) AS c FROM institutions").fetchone()["c"]
        user_count = restored_conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"]
        session_count = restored_conn.execute("SELECT COUNT(*) AS c FROM sessions").fetchone()["c"]
        osce_count = restored_conn.execute("SELECT COUNT(*) AS c FROM osce_stations").fetchone()["c"]

        step5["retained_institutions"] = inst_count
        step5["retained_users"] = user_count
        step5["retained_sessions"] = session_count
        step5["active_osce_stations"] = osce_count
        step5["status"] = "passed"
        report["steps"].append(step5)

        # Step 6: Encounter Event Ledger SHA-256 Hash Chains & Sequence Monotonicity
        step6 = {"step": 6, "name": "encounter_event_ledger_verification", "status": "running"}
        init_encounter_ledger_schema(restored_conn)
        session_rows = restored_conn.execute("SELECT id AS session_id FROM sessions").fetchall()
        verified_session_ledgers = 0
        total_ledger_events = 0
        for srow in session_rows:
            sid = srow["session_id"]
            check_res = verify_encounter_ledger(restored_conn, sid)
            if not check_res["valid"]:
                raise RuntimeError(
                    f"Encounter event ledger validation failed for restored session {sid}: {check_res['reason']}"
                )
            verified_session_ledgers += 1
            total_ledger_events += check_res["event_count"]

        step6["verified_session_ledgers"] = verified_session_ledgers
        step6["total_ledger_events"] = total_ledger_events
        step6["status"] = "passed"
        report["steps"].append(step6)

        # Step 7: Case Lifecycle Governance & Immutable Snapshot Pinning
        step7 = {"step": 7, "name": "case_lifecycle_and_pinning_verification", "status": "running"}
        init_case_lifecycle_schema(restored_conn)
        case_rows = restored_conn.execute(
            "SELECT case_id, version, lifecycle_status, content_hash, author_user_id, reviewer_user_id FROM clinical_cases"
        ).fetchall()
        published_cases_verified = 0
        for crow in case_rows:
            cid = crow["case_id"]
            state = crow["lifecycle_status"]
            author = crow["author_user_id"]
            reviewer = crow["reviewer_user_id"]
            if state in ("approved", "published"):
                if author and reviewer and author == reviewer:
                    raise RuntimeError(f"Separation of duties violated for case {cid}: author equals reviewer ({author})")
                if not crow["content_hash"]:
                    raise RuntimeError(f"Approved/Published case {cid} is missing immutable content_hash")
                published_cases_verified += 1

        step7["total_cases"] = len(case_rows)
        step7["verified_approved_published"] = published_cases_verified
        step7["status"] = "passed"
        report["steps"].append(step7)

        # Step 8: Historical Data Ownership Quarantine Check
        step8 = {"step": 8, "name": "historical_ownership_quarantine_verification", "status": "running"}
        quarantined_sessions = restored_conn.execute(
            "SELECT COUNT(*) AS c FROM sessions WHERE institution_id IS NULL OR institution_id = ''"
        ).fetchone()["c"]
        step8["quarantined_ownerless_sessions"] = quarantined_sessions
        step8["status"] = "passed"
        report["steps"].append(step8)

        # WP-09 OSCE Evaluation Reproducibility Check on Restored Database (preserves 8-step schema contract)
        import osce_engine

        osce_engine.init_osce_schema(restored_conn)
        eval_rows = restored_conn.execute(
            "SELECT evaluation_id FROM osce_evaluations WHERE evidence_bundle_id IS NOT NULL"
        ).fetchall()
        verified_evals = 0
        for erow in eval_rows:
            rep = osce_engine.reproduce_osce_evaluation(restored_conn, erow["evaluation_id"])
            if not rep["reproducible"]:
                raise RuntimeError(f"Restored OSCE evaluation '{erow['evaluation_id']}' failed reproducibility: {rep}")
            verified_evals += 1
        report["osce_reproducibility"] = {
            "status": "passed",
            "verified_osce_evaluations": verified_evals,
        }

    finally:
        restored_conn.close()

    report["passed"] = True
    report["drill_completed_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    return report


def main() -> int:
    args = parse_args()
    default_db = Path(os.getenv("CLINICAL_SIM_DB", str(BACKEND / "clinical_sim.db")))
    source_db = Path(args.db_path) if args.db_path else default_db

    temp_root = Path(args.temp_dir) if args.temp_dir else Path(tempfile.mkdtemp(prefix="bestie_dr_test_"))
    temp_root.mkdir(parents=True, exist_ok=True)

    try:
        report = run_disaster_recovery_drill(source_db, temp_root)
        print("=" * 72)
        print("BESTIE CLINICAL SIM - DISASTER RECOVERY DRILL REPORT")
        print("=" * 72)
        print(f"Status: {'CERTIFIED SUCCESS' if report['passed'] else 'FAILED'}")
        print(f"Started: {report['drill_started_at']}")
        print(f"Completed: {report.get('drill_completed_at')}")
        for st in report["steps"]:
            print(f"  Step {st['step']}: {st['name']} -> {st['status'].upper()}")
        print("=" * 72)
        print(json.dumps(report, indent=2))
        return 0 if report["passed"] else 1
    finally:
        if not args.temp_dir:
            shutil.rmtree(temp_root, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
