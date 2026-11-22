#!/usr/bin/env python3
"""Create idempotent institutional role seed accounts for local evaluation & training.

Refuses to run when APP_ENV=production unless --allow-in-env is explicitly passed.
Never imported by the FastAPI application at runtime.
"""
from __future__ import annotations

import argparse
import os
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))

import main  # noqa: E402
from identity import (  # noqa: E402
    PASSWORD_ITERATIONS,
    _password_record,
    create_user,
    init_identity_schema,
    write_audit_event,
)

DEFAULT_INSTITUTIONS: list[tuple[str, str]] = [
    ("inst-teaching-hospital", "Apex Teaching Hospital & Simulation Center"),
    ("inst-regional-college", "Regional College of Health Sciences"),
]

SEED_ACCOUNTS: list[dict[str, str | None]] = [
    {
        "email": "platform.admin@bestiesim.edu",
        "display_name": "Platform Governance Admin",
        "role": "platform_admin",
        "institution_id": None,
    },
    {
        "email": "hosp.admin@teaching-hospital.edu",
        "display_name": "Samuel Habimana (Hospital Admin)",
        "role": "hospital_admin",
        "institution_id": "inst-teaching-hospital",
    },
    {
        "email": "inst.admin@teaching-hospital.edu",
        "display_name": "Diane Mukamana (Institution Admin)",
        "role": "institution_admin",
        "institution_id": "inst-teaching-hospital",
    },
    {
        "email": "educator@teaching-hospital.edu",
        "display_name": "Prof. Claire Uwimana",
        "role": "educator",
        "institution_id": "inst-teaching-hospital",
    },
    {
        "email": "supervisor@teaching-hospital.edu",
        "display_name": "Dr. Patrick Ndayisaba",
        "role": "clinical_supervisor",
        "institution_id": "inst-teaching-hospital",
    },
    {
        "email": "doctor@teaching-hospital.edu",
        "display_name": "Dr. David Mensah",
        "role": "doctor",
        "institution_id": "inst-teaching-hospital",
    },
    {
        "email": "senior.doctor@teaching-hospital.edu",
        "display_name": "Dr. Eleanor Vance",
        "role": "senior_doctor",
        "institution_id": "inst-teaching-hospital",
    },
    {
        "email": "nurse@teaching-hospital.edu",
        "display_name": "Staff Nurse Amina",
        "role": "nurse",
        "institution_id": "inst-teaching-hospital",
    },
    {
        "email": "pharmacist@teaching-hospital.edu",
        "display_name": "Dr. Jean-Luc Habimana",
        "role": "pharmacist",
        "institution_id": "inst-teaching-hospital",
    },
    {
        "email": "lab@teaching-hospital.edu",
        "display_name": "Dr. Samuel Osei",
        "role": "lab_scientist",
        "institution_id": "inst-teaching-hospital",
    },
    {
        "email": "radiologist@teaching-hospital.edu",
        "display_name": "Dr. Priya Nair",
        "role": "radiologist",
        "institution_id": "inst-teaching-hospital",
    },
    {
        "email": "med.student@teaching-hospital.edu",
        "display_name": "Amara Okafor",
        "role": "medical_student",
        "institution_id": "inst-teaching-hospital",
    },
    {
        "email": "nursing.student@teaching-hospital.edu",
        "display_name": "Grace Uwase",
        "role": "nursing_student",
        "institution_id": "inst-teaching-hospital",
    },
    {
        "email": "learner@teaching-hospital.edu",
        "display_name": "Jean-Paul Mugisha",
        "role": "learner",
        "institution_id": "inst-teaching-hospital",
    },
    {
        "email": "educator@regional-college.edu",
        "display_name": "Prof. Kofi Boateng",
        "role": "educator",
        "institution_id": "inst-regional-college",
    },
    {
        "email": "med.student@regional-college.edu",
        "display_name": "Aline Mutoni",
        "role": "medical_student",
        "institution_id": "inst-regional-college",
    },
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Seed local role evaluation accounts.")
    parser.add_argument(
        "--password",
        default=os.environ.get("BESTIE_SEED_PASSWORD") or "BestieSim2026!",
        help="Initial password applied to seeded accounts (min 12 chars).",
    )
    parser.add_argument(
        "--reset-passwords",
        action="store_true",
        help="If a seed email already exists, reset its password and reactivate it.",
    )
    parser.add_argument(
        "--allow-in-production",
        action="store_true",
        help="Explicit acknowledgement if running when APP_ENV=production.",
    )
    return parser.parse_args()


def run_seed() -> int:
    args = parse_args()
    app_env = os.environ.get("APP_ENV", "development").strip().lower()
    if app_env == "production" and not args.allow_in_production:
        raise SystemExit("Refusing to seed accounts when APP_ENV=production without --allow-in-production.")
    if len(args.password) < 12:
        raise SystemExit("Seed password must contain at least 12 characters.")

    main.init_db()
    db = main.conn()
    db.execute("PRAGMA foreign_keys=ON")
    init_identity_schema(db)

    now = main.now()
    created: list[dict[str, str]] = []
    updated: list[dict[str, str]] = []
    skipped: list[dict[str, str]] = []

    try:
        db.execute("BEGIN IMMEDIATE")
        for inst_id, inst_name in DEFAULT_INSTITUTIONS:
            existing_inst = db.execute(
                "SELECT institution_id FROM institutions WHERE institution_id=?",
                (inst_id,),
            ).fetchone()
            if not existing_inst:
                db.execute(
                    "INSERT INTO institutions(institution_id, name, status, created_at) VALUES(?,?,?,?)",
                    (inst_id, inst_name, "active", now),
                )

        for spec in SEED_ACCOUNTS:
            email = str(spec["email"]).strip().casefold()
            existing = db.execute(
                "SELECT user_id, role, institution_id, status FROM users WHERE email_normalized=?",
                (email,),
            ).fetchone()
            if existing:
                if args.reset_passwords:
                    salt = secrets.token_bytes(16)
                    pw_hash = _password_record(args.password, salt, PASSWORD_ITERATIONS)
                    db.execute(
                        "UPDATE users SET display_name=?, role=?, institution_id=?, status='active', "
                        "password_salt=?, password_hash=?, password_iterations=?, updated_at=? WHERE user_id=?",
                        (
                            spec["display_name"],
                            spec["role"],
                            spec["institution_id"],
                            salt.hex(),
                            pw_hash,
                            PASSWORD_ITERATIONS,
                            now,
                            existing["user_id"],
                        ),
                    )
                    updated.append({"email": email, "role": str(spec["role"]), "inst": str(spec["institution_id"] or "GLOBAL")})
                else:
                    skipped.append({"email": email, "role": str(existing["role"]), "inst": str(existing["institution_id"] or "GLOBAL")})
                continue

            uid = create_user(
                db,
                email=email,
                display_name=str(spec["display_name"]),
                password=args.password,
                role=str(spec["role"]),
                institution_id=spec["institution_id"],
            )
            write_audit_event(
                db,
                actor_user_id=None,
                institution_id=spec["institution_id"],
                action="seed.user_created",
                resource_type="user",
                resource_id=uid,
                outcome="success",
                metadata_json=main.canonical_json({"role": spec["role"], "email": email}),
            )
            created.append({"email": email, "role": str(spec["role"]), "inst": str(spec["institution_id"] or "GLOBAL")})

        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()

    print(f"Seed complete. Created={len(created)} Updated={len(updated)} Skipped={len(skipped)}")
    for row in created + updated + skipped:
        print(f"  - {row['email']:<38} role={row['role']:<20} inst={row['inst']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(run_seed())
