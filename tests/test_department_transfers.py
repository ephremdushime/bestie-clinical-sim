"""Phase 1 Milestone 4 tests: Connected 23-Department Hospital Graph, Transport Safety Gates,
and Multi-Hop Patient Transfer Continuity (Emergency -> Laboratory -> Radiology -> Emergency -> Inpatient Ward -> ICU).
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))

import auth_routes  # noqa: E402
import department_transfers  # noqa: E402
import encounter_ledger  # noqa: E402
import main  # noqa: E402
from identity import create_user, init_identity_schema, issue_session  # noqa: E402


# ------------------------------------------------------------------ pure unit & SQLite tests

def test_hospital_department_catalogue_covers_all_23_zones_and_valid_routes():
    required = {
        "entrance_reception",
        "waiting_area",
        "triage",
        "consultation",
        "examination",
        "emergency",
        "resus",
        "nurses_station",
        "inpatient_ward",
        "internal_medicine",
        "icu",
        "operating_theatre",
        "recovery",
        "laboratory",
        "radiology",
        "pharmacy",
        "maternity",
        "paediatrics",
        "neonatal",
        "surgery",
        "physiotherapy",
        "staff_area",
        "corridor_main",
    }
    assert required <= set(department_transfers.HOSPITAL_DEPARTMENTS.keys())
    for dept_id, meta in department_transfers.HOSPITAL_DEPARTMENTS.items():
        assert meta["rooms"], f"{dept_id} missing rooms"
        assert meta["equipment_available"], f"{dept_id} missing equipment_available"
        assert meta["assigned_staff_roles"], f"{dept_id} missing assigned_staff_roles"
        for neighbor in meta["connected_to"]:
            assert neighbor in department_transfers.HOSPITAL_DEPARTMENTS, f"{dept_id} connects to unknown {neighbor}"

    # Verify alias resolution and BFS transport route calculation
    assert department_transfers.resolve_department_id("ed") == "emergency"
    assert department_transfers.resolve_department_id("rad") == "radiology"
    assert department_transfers.resolve_department_id("ward") == "inpatient_ward"
    assert department_transfers.resolve_department_id("obs") == "maternity"
    assert department_transfers.resolve_department_id("peds") == "paediatrics"

    route_direct = department_transfers.compute_transport_route("resus", "radiology")
    assert route_direct == ["resus", "radiology"]
    route_multi = department_transfers.compute_transport_route("waiting_area", "icu")
    assert route_multi[0] == "waiting_area" and route_multi[-1] == "icu"
    assert len(route_multi) >= 3


def _setup_sqlite_transfer_db():
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    init_identity_schema(db)
    db.execute(
        """CREATE TABLE sessions(
             id INTEGER PRIMARY KEY AUTOINCREMENT,
             learner TEXT,
             case_id TEXT,
             mode TEXT,
             created_at TEXT,
             status TEXT DEFAULT 'active',
             events TEXT DEFAULT '[]',
             owner_user_id TEXT,
             institution_id TEXT
           )"""
    )
    encounter_ledger.init_encounter_ledger_schema(db)
    department_transfers.init_department_transfer_schema(db)
    db.execute("INSERT INTO institutions(institution_id,name,created_at) VALUES('inst-1','UTH','2026-01-01T00:00:00+00:00')")
    db.execute(
        "INSERT INTO sessions(id,learner,case_id,mode,created_at,institution_id) VALUES(1,'Student','respiratory-severe-001','practice','2026-11-19T08:00:00+00:00','inst-1')"
    )
    return db


def test_transfer_blocked_before_initial_assessment_or_while_critically_hypoxaemic():
    db = _setup_sqlite_transfer_db()
    case = main.CASES["respiratory-severe-001"]
    actor = {"user_id": "u-1", "display_name": "Student", "role": "medical_student", "institution_id": "inst-1"}
    s_row = db.execute("SELECT * FROM sessions WHERE id=1").fetchone()

    # Gate 1: No assessment recorded yet
    with pytest.raises(department_transfers.DepartmentTransferError, match="INVALID TRANSFER BLOCKED"):
        department_transfers.transfer_patient(
            db, session_row=s_row, case=case, actor=actor,
            to_department="radiology", reason_for_transfer="Send for chest X-ray",
        )

    # Record initial exam (patient still has baseline SpO2 88% without oxygen)
    encounter_ledger.append_event(db, 1, {"type": "sim_examine", "key": "auscultate:right_lower", "finding": "Crackles"})
    s_row = db.execute("SELECT * FROM sessions WHERE id=1").fetchone()

    # Gate 2: Critically hypoxaemic (SpO2 88% < 90%) without oxygen cannot go to radiology/laboratory
    with pytest.raises(department_transfers.DepartmentTransferError, match="UNSAFE PATIENT TRANSPORT BLOCKED"):
        department_transfers.transfer_patient(
            db, session_row=s_row, case=case, actor=actor,
            to_department="radiology", reason_for_transfer="Portable/suite chest X-ray",
        )


def test_inpatient_and_icu_transfer_requires_structured_sbar_handover():
    db = _setup_sqlite_transfer_db()
    case = main.CASES["respiratory-severe-001"]
    actor = {"user_id": "u-1", "display_name": "Student", "role": "medical_student", "institution_id": "inst-1"}

    # Start oxygen so SpO2 rises from 88% to 94%
    encounter_ledger.append_event(db, 1, {"type": "sim_intervene", "key": "oxygen", "label": "Start supplemental oxygen"})
    s_row = db.execute("SELECT * FROM sessions WHERE id=1").fetchone()

    # Gate 3: Transfer to inpatient_ward or icu without SBAR is blocked
    with pytest.raises(department_transfers.DepartmentTransferError, match="HANDOVER REQUIRED"):
        department_transfers.transfer_patient(
            db, session_row=s_row, case=case, actor=actor,
            to_department="icu", reason_for_transfer="Step up to ICU for respiratory support",
        )

    # Supplying inline SBAR succeeds and updates current_department
    trf = department_transfers.transfer_patient(
        db,
        session_row=s_row,
        case=case,
        actor=actor,
        to_department="icu",
        reason_for_transfer="Step up to ICU for severe pneumonia and sepsis monitoring",
        sbar={
            "situation": "48M with severe right lower lobe pneumonia and sepsis",
            "background": "4-day productive cough and fever; penicillin allergy (rash)",
            "assessment": "SpO2 improved 88% -> 94% on oxygen; HR 114, BP 92/58",
            "recommendation": "ICU admission for close monitoring and IV Ceftriaxone + fluids",
        },
    )
    assert trf["sending_department"] == "resus"
    assert trf["receiving_department"] == "icu"
    assert department_transfers.get_session_location(db, 1)["department_id"] == "icu"


# ------------------------------------------------------------------ HTTP API integration tests

PW = "secure-hospital-password-123"


@pytest.fixture()
def transfer_api(tmp_path, monkeypatch):
    db_path = tmp_path / "department-transfers.db"
    monkeypatch.setattr(main, "DB_PATH", db_path)
    monkeypatch.setattr(auth_routes, "DB_PATH", db_path)
    monkeypatch.setattr(main, "APP_ENV", "development")
    monkeypatch.setenv("CORS_ORIGINS", "https://hospital.example.edu")
    main.init_db()
    with sqlite3.connect(db_path) as db:
        db.row_factory = sqlite3.Row
        init_identity_schema(db)
        db.execute(
            "INSERT OR IGNORE INTO institutions(institution_id,name,created_at) VALUES(?,?,?)",
            ("inst-trf", "Connected Teaching Hospital", main.now()),
        )
        stu_uid = create_user(
            db, email="student-trf@hospital.example.edu", display_name="Student Transfer",
            password=PW, role="medical_student", institution_id="inst-trf",
        )
        hdr = {"Authorization": f"Bearer {issue_session(db, stu_uid)}"}
        db.commit()
    with TestClient(main.app) as client:
        yield client, hdr, db_path


def test_multi_hop_connected_patient_journey_preserves_encounter_continuity(transfer_api):
    """Verify Emergency -> Laboratory -> Radiology -> Emergency -> Inpatient Ward -> ICU continuity."""
    client, stu_hdr, _ = transfer_api

    depts_res = client.get("/api/hospital/departments", headers=stu_hdr)
    assert depts_res.status_code == 200
    assert depts_res.json()["total"] == 23

    s_res = client.post(
        "/api/sessions",
        headers=stu_hdr,
        json={"learner": "Student Transfer", "case_id": "respiratory-severe-001", "mode": "practice"},
    )
    assert s_res.status_code == 200
    sid = s_res.json()["session_id"]

    # Initial clinical actions in Emergency Resus
    client.post(f"/api/sessions/{sid}/chat", headers=stu_hdr, json={"message": "When did the breathlessness start?"})
    client.post(f"/api/sessions/{sid}/examine", headers=stu_hdr, json={"action": "auscultate:right_lower"})

    # Unsafe transport to radiology before oxygen stabilization is rejected (HTTP 422)
    unsafe = client.post(
        f"/api/sessions/{sid}/transfers",
        headers=stu_hdr,
        json={"to_department": "radiology", "reason_for_transfer": "Chest X-ray before oxygen"},
    )
    assert unsafe.status_code == 422
    assert "hypoxaemic" in unsafe.json()["detail"].lower()

    # Stabilize with oxygen, order lab + imaging, and prescribe safe antibiotic + fluids
    client.post(f"/api/sessions/{sid}/intervene", headers=stu_hdr, json={"action": "oxygen"})
    client.post(f"/api/sessions/{sid}/investigations", headers=stu_hdr, json={"test_id": "fbc", "indication": "Inflammatory response in pneumonia"})
    client.post(f"/api/sessions/{sid}/investigations", headers=stu_hdr, json={"test_id": "chest-xray", "indication": "Suspected right lower lobe consolidation"})
    client.post(f"/api/sessions/{sid}/prescriptions", headers=stu_hdr, json={"med_id": "iv-ceftriaxone", "indication": "Severe CAP with penicillin allergy"})
    client.post(f"/api/sessions/{sid}/prescriptions", headers=stu_hdr, json={"med_id": "iv-nacl-500", "indication": "Hypotension in sepsis"})

    # Hop 1: Emergency (resus) -> Laboratory
    h1 = client.post(
        f"/api/sessions/{sid}/transfers",
        headers=stu_hdr,
        json={"to_department": "laboratory", "reason_for_transfer": "Deliver urgent blood culture and FBC specimens"},
    )
    assert h1.status_code == 200, h1.text
    assert h1.json()["sending_department"] == "resus"
    assert h1.json()["receiving_department"] == "laboratory"

    # Hop 2: Laboratory -> Radiology
    h2 = client.post(
        f"/api/sessions/{sid}/transfers",
        headers=stu_hdr,
        json={"to_department": "radiology", "reason_for_transfer": "Proceed to diagnostic radiology for chest X-ray review"},
    )
    assert h2.status_code == 200, h2.text
    assert h2.json()["receiving_department"] == "radiology"

    # Hop 3: Radiology -> Emergency
    h3 = client.post(
        f"/api/sessions/{sid}/transfers",
        headers=stu_hdr,
        json={"to_department": "emergency", "reason_for_transfer": "Return to Emergency Department acute bay after imaging"},
    )
    assert h3.status_code == 200, h3.text
    assert h3.json()["receiving_department"] == "emergency"

    # Hop 4: Emergency -> Inpatient Ward (requires SBAR)
    h4 = client.post(
        f"/api/sessions/{sid}/transfers",
        headers=stu_hdr,
        json={
            "to_department": "inpatient_ward",
            "reason_for_transfer": "Admit to inpatient medical ward after initial ED stabilization",
            "sbar": {
                "situation": "48M admitted with right lower lobe pneumonia",
                "background": "4-day cough and fever; penicillin allergy (rash)",
                "assessment": "SpO2 94% on oxygen, BP 104/66 post crystalloid bolus, on IV Ceftriaxone",
                "recommendation": "Continue oxygen, IV Ceftriaxone, and 4-hourly observations on ward",
            },
        },
    )
    assert h4.status_code == 200, h4.text
    assert h4.json()["receiving_department"] == "inpatient_ward"
    assert h4.json()["handover_id"].startswith("sbar-")

    # Hop 5: Inpatient Ward -> ICU
    h5 = client.post(
        f"/api/sessions/{sid}/transfers",
        headers=stu_hdr,
        json={
            "to_department": "icu",
            "reason_for_transfer": "Step up to ICU/HDU for closer respiratory and haemodynamic monitoring",
            "sbar": {
                "situation": "48M with severe CAP transferred from ward to ICU for high-acuity monitoring",
                "background": "Admitted via ED with hypoxaemia and hypotension; penicillin allergy",
                "assessment": "Requires continuous arterial/telemetry monitoring and titrated oxygen",
                "recommendation": "Accept to ICU Bed 01 and review blood culture sensitivities",
            },
        },
    )
    assert h5.status_code == 200, h5.text
    assert h5.json()["receiving_department"] == "icu"
    assert h5.json()["bed_id"] == "ICU-01"
    assert len(h5.json()["outstanding_investigations"]) == 2
    assert "oxygen" in h5.json()["active_treatments"]["physiological_interventions"]
    assert len(h5.json()["active_treatments"]["medications"]) == 2

    # Verify full transfer trail and encounter continuity
    trail = client.get(f"/api/sessions/{sid}/transfers", headers=stu_hdr).json()
    assert trail["total_transfers"] == 5
    assert trail["department_journey"] == [
        "resus",
        "laboratory",
        "radiology",
        "emergency",
        "inpatient_ward",
        "icu",
    ]
    assert trail["current_location"]["department_id"] == "icu"

    enc = client.get(f"/api/sessions/{sid}/encounter", headers=stu_hdr).json()
    assert enc["ledger_verification"]["valid"] is True
    assert enc["transfer_history"]["total_transfers"] == 5
    assert len(enc["examination_findings"]) == 1
    assert len(enc["investigations"]) == 2
    assert len(enc["prescriptions"]) == 2

    replay = client.get(f"/api/sessions/{sid}/replay", headers=stu_hdr).json()
    assert replay["ledger_verification"]["valid"] is True
    assert sum(1 for item in replay["timeline"] if item["category"] == "transfer") == 5
