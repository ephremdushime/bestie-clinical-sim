#!/usr/bin/env python3
"""WP-06 Migration & Rollback CLI: Strict Cross-Institution Hospital Tenant Isolation.

Usage:
  python scripts/migrate_wp06_tenant_isolation.py upgrade --db-path backend/clinical_sim.db
  python scripts/migrate_wp06_tenant_isolation.py rollback --db-path backend/clinical_sim.db
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))

import case_lifecycle  # noqa: E402
from hospital_workflows import (  # noqa: E402
    init_hospital_schema,
    migrate_hospital_tenant_isolation,
    rollback_hospital_tenant_isolation,
)


def main() -> int:
    parser = argparse.ArgumentParser(description="WP-06 hospital tenant isolation migration and rollback tool.")
    parser.add_argument("action", choices=["upgrade", "rollback"])
    parser.add_argument("--db-path", default=str(BACKEND / "clinical_sim.db"), help="Path to SQLite database.")
    args = parser.parse_args()

    db_path = Path(args.db_path)
    conn = sqlite3.connect(db_path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        if args.action == "upgrade":
            cases = case_lifecycle.load_builtin_cases()
            init_hospital_schema(conn, cases)
            result = migrate_hospital_tenant_isolation(conn, cases_dict=cases)
            conn.commit()
            print(json.dumps({"action": "upgrade", "db_path": str(db_path), "result": result}, indent=2))
        else:
            result = rollback_hospital_tenant_isolation(conn)
            conn.commit()
            print(json.dumps({"action": "rollback", "db_path": str(db_path), "result": result}, indent=2))
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
