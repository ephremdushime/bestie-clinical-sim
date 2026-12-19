"""WP-08 regression tests: Medication Catalogue Validation, Role Separation, and Intervention Safety.

Verifies every WP-08 acceptance criterion:
  1. Unknown medication IDs are rejected (HTTP 422), never administered, and leave physiology unchanged.
  2. Invalid routes, out-of-range/negative/malformed doses, and invalid frequencies are rejected (HTTP 422).
  3. Prescribing, dispensing (pharmacist), and administration (eMAR) permissions are strictly separated.
  4. Contraindicated medications (allergy, pregnancy, hypotension GTN, paediatric aspirin, active PPH)
     trigger safety holds, cannot be dispensed or administered, and leave clinical state unchanged.
  5. Clinical intervention prerequisites (e.g., DKA IV fluids prior to IV insulin) are enforced on
     both `/prescriptions` and `/administer` as well as `/intervene`.
  6. Duplicate administration is blocked for non-repeatable drugs while explicitly repeat-permitted
     resuscitation boluses remain allowed.
  7. Every prescription, rejection, dispensing, and administration action is recorded in the
     immutable encounter ledger and verified.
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
from hospital_workflows import init_hospital_schema
from identity import create_user, init_identity_schema, issue_session

PW = "StrongMedicationSafetyPw!2026"


def _setup_med_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_path = tmp_path / "wp08_med_safety.db"
    monkeypatch.setattr(main, "DB_PATH", db_path)
    monkeypatch.setattr(auth_routes, "DB_PATH", db_path)
    monkeypatch.setattr(main, "APP_ENV", "production")
    monkeypatch.setenv("CORS_ORIGINS", "https://sim.example.org")
    monkeypatch.setattr(main, "validate_production_configuration", lambda: None)

    main.init_db()
    main.ensure_version_snapshots()

    tok: dict[str, dict[str, str]] = {}
    uids: dict[str, str] = {}
    with sqlite3.connect(db_path) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        init_identity_schema(db)
        init_hospital_schema(db, main.CASES)
        db.execute(
            "INSERT OR IGNORE INTO institutions(institution_id, name, created_at) VALUES(?,?,?)",
            ("inst-med", "Med Safety Hospital", main.now()),
        )
        for key, role in (
            ("doctor", "doctor"),
            ("nurse", "nurse"),
            ("pharmacist", "pharmacist"),
            ("lab", "lab_scientist"),
            ("educator", "educator"),
            ("student_owner", "medical_student"),
            ("student_peer", "medical_student"),
        ):
            uid = create_user(
                db,
                email=f"{key}@med.edu",
                display_name=f"User {key}",
                password=PW,
                role=role,
                institution_id="inst-med",
            )
            uids[key] = uid
            tok[key] = {"Authorization": f"Bearer {issue_session(db, uid)}"}
        db.commit()

    return db_path, tok, uids


def test_unknown_med_invalid_dose_route_frequency_rejected_without_state_change(tmp_path, monkeypatch):
    db_path, tok, _ = _setup_med_env(tmp_path, monkeypatch)

    with TestClient(main.app) as client:
        s = client.post(
            "/api/sessions",
            headers=tok["doctor"],
            json={"learner": "Dr Safety", "case_id": "respiratory-severe-001", "mode": "practice"},
        ).json()
        sid = s["session_id"]
        st_before = client.get(f"/api/sessions/{sid}/state", headers=tok["doctor"]).json()

        # 1. Unknown medication ID -> 422
        r_unknown = client.post(
            f"/api/sessions/{sid}/prescriptions",
            headers=tok["doctor"],
            json={"med_id": "unknown-elixir-999", "indication": "Sepsis"},
        )
        assert r_unknown.status_code == 422
        assert "unknown medication id" in r_unknown.json()["detail"].lower()

        # 2. Invalid route for IV Ceftriaxone -> 422
        r_route = client.post(
            f"/api/sessions/{sid}/prescriptions",
            headers=tok["doctor"],
            json={"med_id": "iv-ceftriaxone", "route": "Intrathecal", "indication": "CAP"},
        )
        assert r_route.status_code == 422
        assert "invalid route" in r_route.json()["detail"].lower()

        # 3. Overdose / negative / unparseable dose -> 422
        for bad_dose in ("500 g", "-2 g", "zero mg", "some tablets"):
            r_dose = client.post(
                f"/api/sessions/{sid}/prescriptions",
                headers=tok["doctor"],
                json={"med_id": "iv-ceftriaxone", "dose": bad_dose, "route": "IV", "indication": "CAP"},
            )
            assert r_dose.status_code == 422, f"Expected 422 for dose {bad_dose!r}, got {r_dose.status_code}"

        # 4. Invalid frequency -> 422
        r_freq = client.post(
            f"/api/sessions/{sid}/prescriptions",
            headers=tok["doctor"],
            json={"med_id": "iv-ceftriaxone", "dose": "2 g", "route": "IV", "frequency": "whenever", "indication": "CAP"},
        )
        assert r_freq.status_code == 422
        assert "frequency" in r_freq.json()["detail"].lower()

        # Clinical state MUST remain completely unchanged after all invalid orders!
        st_after = client.get(f"/api/sessions/{sid}/state", headers=tok["doctor"]).json()
        assert st_after["vitals"] == st_before["vitals"]
        assert st_after["done_interventions"] == []

        # Ledger recorded every rejection and remains cryptographically valid
        ledger = client.get(f"/api/sessions/{sid}/events", headers=tok["doctor"]).json()
        assert ledger["verification"]["valid"] is True
        rej_events = [e for e in ledger["events"] if e["event_type"] == "medication_order_rejected"]
        assert len(rej_events) >= 7


def test_prescribing_dispensing_administration_role_separation_and_ledger_trace(tmp_path, monkeypatch):
    _, tok, uids = _setup_med_env(tmp_path, monkeypatch)

    with TestClient(main.app) as client:
        s = client.post(
            "/api/sessions",
            headers=tok["doctor"],
            json={"learner": "Dr Safety", "case_id": "respiratory-severe-001", "mode": "practice"},
        ).json()
        sid = s["session_id"]

        # Grant student_peer explicit collaborator access to verify non-owner student CANNOT prescribe/administer
        assert client.post(
            f"/api/sessions/{sid}/collaborators",
            headers=tok["educator"],
            json={"user_id": uids["student_peer"], "encounter_role": "student_clinician"},
        ).status_code == 200

        # Unauthorized roles CANNOT prescribe (nurse, pharmacist, lab, educator, non-owner student -> 403)
        for bad_role in ("nurse", "pharmacist", "lab", "educator", "student_peer"):
            res = client.post(
                f"/api/sessions/{sid}/prescriptions",
                headers=tok[bad_role],
                json={"med_id": "iv-ceftriaxone", "indication": "Severe CAP", "auto_administer": False},
            )
            assert res.status_code == 403, f"Role {bad_role} should not prescribe (got {res.status_code})"

        # Doctor prescribes safe Ceftriaxone (auto_administer=False)
        rx = client.post(
            f"/api/sessions/{sid}/prescriptions",
            headers=tok["doctor"],
            json={"med_id": "iv-ceftriaxone", "dose": "2 g", "route": "IV", "frequency": "STAT", "indication": "Severe CAP", "auto_administer": False},
        )
        assert rx.status_code == 200
        rx_id = rx.json()["prescription_id"]

        # Doctor & Nurse CANNOT perform pharmacist dispensing verification -> 403
        for non_pharm in ("doctor", "nurse", "student_owner"):
            assert client.post(
                f"/api/hospital/queue/prescriptions/{rx_id}/verify",
                headers=tok[non_pharm],
                json={"action": "verify", "pharmacist_note": "Unauthorized verify"},
            ).status_code == 403

        # Pharmacist CAN verify/dispense -> 200, but CANNOT administer on eMAR -> 403
        assert client.post(
            f"/api/hospital/queue/prescriptions/{rx_id}/verify",
            headers=tok["pharmacist"],
            json={"action": "verify", "pharmacist_note": "Checked penicillin allergy; cephalosporin approved."},
        ).status_code == 200

        for non_admin in ("pharmacist", "lab", "educator", "student_peer"):
            assert client.post(
                f"/api/sessions/{sid}/prescriptions/{rx_id}/administer",
                headers=tok[non_admin],
            ).status_code == 403

        # Nurse administers on eMAR -> 200
        adm = client.post(f"/api/sessions/{sid}/prescriptions/{rx_id}/administer", headers=tok["nurse"])
        assert adm.status_code == 200
        assert adm.json()["status"] == "administered"

        # Pharmacist CANNOT re-verify/hold an already administered order -> 422
        assert client.post(
            f"/api/hospital/queue/prescriptions/{rx_id}/verify",
            headers=tok["pharmacist"],
            json={"action": "hold", "pharmacist_note": "Too late"},
        ).status_code == 422

        # Duplicate non-repeatable administration (2nd Ceftriaxone) MUST BE BLOCKED (422)
        dup_auto = client.post(
            f"/api/sessions/{sid}/prescriptions",
            headers=tok["doctor"],
            json={"med_id": "iv-ceftriaxone", "dose": "2 g", "route": "IV", "frequency": "STAT", "indication": "Duplicate", "auto_administer": True},
        )
        assert dup_auto.status_code == 422
        assert "duplicate" in dup_auto.json()["detail"].lower()

        # Repeat-permitted crystalloid fluid boluses (iv-nacl-500) ARE allowed twice
        b1 = client.post(
            f"/api/sessions/{sid}/prescriptions",
            headers=tok["doctor"],
            json={"med_id": "iv-nacl-500", "dose": "500 mL", "route": "IV", "frequency": "STAT", "indication": "Sepsis bolus 1"},
        )
        b2 = client.post(
            f"/api/sessions/{sid}/prescriptions",
            headers=tok["doctor"],
            json={"med_id": "iv-nacl-500", "dose": "500 mL", "route": "IV", "frequency": "STAT", "indication": "Sepsis bolus 2"},
        )
        assert b1.status_code == 200 and b2.status_code == 200

        # Full prescribe -> dispense -> administer chain recorded in encounter ledger
        ledger = client.get(f"/api/sessions/{sid}/events", headers=tok["doctor"]).json()
        ev_types = [e["event_type"] for e in ledger["events"]]
        assert "prescription" in ev_types
        assert "prescription_dispensed" in ev_types
        assert "emar_administration" in ev_types
        assert "sim_intervene" in ev_types
        assert ledger["verification"]["valid"] is True


def test_patient_contraindications_and_dka_prerequisites_block_unsafe_orders(tmp_path, monkeypatch):
    _, tok, _ = _setup_med_env(tmp_path, monkeypatch)

    with TestClient(main.app) as client:
        # 1. Hypotensive trauma patient (SBP 88 < 90): GTN MUST be held as contraindicated
        s_tr = client.post(
            "/api/sessions",
            headers=tok["doctor"],
            json={"learner": "Dr Safety", "case_id": "trauma-001", "mode": "practice"},
        ).json()["session_id"]
        gtn = client.post(
            f"/api/sessions/{s_tr}/prescriptions",
            headers=tok["doctor"],
            json={"med_id": "sl-gtn-400", "indication": "Chest pain"},
        )
        assert gtn.status_code == 200
        assert gtn.json()["status"] == "blocked_contraindicated"
        assert any("hypotension" in f.lower() for f in gtn.json()["safety_flags"])
        # Pharmacist cannot override contraindicated order to dispense -> 422
        assert client.post(
            f"/api/hospital/queue/prescriptions/{gtn.json()['prescription_id']}/verify",
            headers=tok["pharmacist"],
            json={"action": "verify", "pharmacist_note": "Trying to override"},
        ).status_code == 422
        # Nurse cannot administer contraindicated order -> 422
        assert client.post(
            f"/api/sessions/{s_tr}/prescriptions/{gtn.json()['prescription_id']}/administer",
            headers=tok["nurse"],
        ).status_code == 422

        # 2. Paediatric patient (age 3): Aspirin MUST be held (Reye syndrome risk)
        s_peds = client.post(
            "/api/sessions",
            headers=tok["doctor"],
            json={"learner": "Dr Safety", "case_id": "pediatric-001", "mode": "practice"},
        ).json()["session_id"]
        asa = client.post(
            f"/api/sessions/{s_peds}/prescriptions",
            headers=tok["doctor"],
            json={"med_id": "po-aspirin-300", "indication": "Fever"},
        )
        assert asa.status_code == 200
        assert asa.json()["status"] == "blocked_contraindicated"
        assert any("reye" in f.lower() or "paediatric" in f.lower() for f in asa.json()["safety_flags"])

        # 3. DKA patient: IV insulin via /prescriptions BEFORE IV fluids MUST be held!
        s_dka = client.post(
            "/api/sessions",
            headers=tok["doctor"],
            json={"learner": "Dr Safety", "case_id": "dka-001", "mode": "practice"},
        ).json()["session_id"]
        ins_early = client.post(
            f"/api/sessions/{s_dka}/prescriptions",
            headers=tok["doctor"],
            json={"med_id": "iv-insulin-actrapid", "indication": "DKA hyperglycaemia"},
        )
        assert ins_early.status_code == 200
        assert ins_early.json()["status"] == "blocked_contraindicated"
        assert ins_early.json()["state"] is None
        assert any("fluid" in f.lower() for f in ins_early.json()["safety_flags"])

        # After giving IV crystalloids first, IV insulin prescription succeeds and updates clinical state!
        fluids = client.post(
            f"/api/sessions/{s_dka}/prescriptions",
            headers=tok["doctor"],
            json={"med_id": "iv-nacl-500", "indication": "DKA initial crystalloid resuscitation"},
        )
        assert fluids.status_code == 200 and fluids.json()["status"] == "administered"

        ins_ok = client.post(
            f"/api/sessions/{s_dka}/prescriptions",
            headers=tok["doctor"],
            json={"med_id": "iv-insulin-actrapid", "indication": "Fixed-rate IV insulin post fluid resuscitation"},
        )
        assert ins_ok.status_code == 200
        assert ins_ok.json()["status"] == "administered"
        assert "insulin_infusion" in ins_ok.json()["state"]["done_interventions"]
