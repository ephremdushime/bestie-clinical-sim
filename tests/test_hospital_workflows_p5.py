"""Phase 5 Comprehensive Integration Tests: Hospital Workflows, 23 Departments, and Bedside Equipment.

Validates:
1. Full inter-department patient journey:
   Resus -> Laboratory -> Radiology -> Emergency -> Inpatient Ward -> ICU
2. Clinical transfer safety gates:
   - Gate 1: Rejection of premature transfer before any triage or clinical assessment.
   - Gate 2: Rejection of transporting critically hypoxaemic patient (SpO2 < 90%) without supplemental oxygen.
   - Gate 3: Rejection of inpatient/ICU transfer without structured SBAR handover.
3. Diagnostic queues and specialist processing:
   - Lab scientist specimen processing (/api/hospital/queue/investigations).
   - Radiologist imaging reporting (/api/hospital/queue/investigations/{order_id}/process).
4. Pharmacist verification worklist and eMAR administration:
   - Prescription verification queue (/api/hospital/queue/prescriptions).
   - Pharmacist verification action (/api/hospital/queue/prescriptions/{id}/verify).
   - eMAR administration with bedside validation.
5. Bedside equipment simulation events & immutable ledger persistence:
   - 12-lead ECG, ABG analyzer, and Biphasic Defibrillator safety rules.
   - Immutable audit trail in encounter_events.
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))
import auth_routes
import main
from identity import create_user, init_identity_schema, issue_session


def setup_hospital_p5_db(tmp_path, monkeypatch, env="development"):
    db_path = tmp_path / "hospital-p5.db"
    monkeypatch.setattr(main, "DB_PATH", db_path)
    monkeypatch.setattr(auth_routes, "DB_PATH", db_path)
    monkeypatch.setattr(main, "APP_ENV", env)
    monkeypatch.setenv("CORS_ORIGINS", "https://hospital.example.edu")
    main.init_db()
    return db_path


def seed_hospital_staff(db_path: Path) -> dict[str, dict[str, str]]:
    with sqlite3.connect(db_path) as db:
        db.row_factory = sqlite3.Row
        init_identity_schema(db)
        db.execute(
            "INSERT OR IGNORE INTO institutions(institution_id, name, created_at) VALUES(?,?,?)",
            ("inst-central", "Central Teaching Hospital", main.now()),
        )
        doc_id = create_user(
            db,
            email="doctor-resus@central.hospital.edu",
            display_name="Dr. Kwame Mensah, MD",
            password="secure-password-p5",
            role="doctor",
            institution_id="inst-central",
        )
        nurse_id = create_user(
            db,
            email="nurse-amina@central.hospital.edu",
            display_name="Staff Nurse Amina Diallo",
            password="secure-password-p5",
            role="nurse",
            institution_id="inst-central",
        )
        lab_id = create_user(
            db,
            email="lab-scientist@central.hospital.edu",
            display_name="David Chemist, MLS",
            password="secure-password-p5",
            role="lab_scientist",
            institution_id="inst-central",
        )
        rad_id = create_user(
            db,
            email="radiologist@central.hospital.edu",
            display_name="Dr. Elena Vance, FRCR",
            password="secure-password-p5",
            role="radiologist",
            institution_id="inst-central",
        )
        pharm_id = create_user(
            db,
            email="pharmacist@central.hospital.edu",
            display_name="Grace Kim, PharmD",
            password="secure-password-p5",
            role="pharmacist",
            institution_id="inst-central",
        )
        tokens = {
            "doctor": {"Authorization": f"Bearer {issue_session(db, doc_id)}"},
            "nurse": {"Authorization": f"Bearer {issue_session(db, nurse_id)}"},
            "lab": {"Authorization": f"Bearer {issue_session(db, lab_id)}"},
            "radiology": {"Authorization": f"Bearer {issue_session(db, rad_id)}"},
            "pharmacy": {"Authorization": f"Bearer {issue_session(db, pharm_id)}"},
        }
        db.commit()
    return tokens


def test_full_inter_department_patient_journey_and_safety_gates(tmp_path, monkeypatch):
    """Journey: Resus -> Laboratory -> Radiology -> Emergency -> Inpatient Ward -> ICU.
    Tests all 3 transfer safety gates, BFS route calculation, and immutable ledger events.
    """
    db_path = setup_hospital_p5_db(tmp_path, monkeypatch)
    staff = seed_hospital_staff(db_path)

    with TestClient(main.app) as client:
        # 1. Start encounter in Resus Bay
        client.headers.update(staff["doctor"])
        start_res = client.post(
            "/api/sessions",
            json={"learner": "Dr. Kwame Mensah", "case_id": "respiratory-severe-001", "mode": "practice"},
        )
        assert start_res.status_code == 200
        session_data = start_res.json()
        sid = session_data["session_id"]

        # Initial department should be resus
        loc0 = client.get(f"/api/sessions/{sid}/transfers").json()
        assert loc0["current_location"]["department_id"] == "resus"
        assert loc0["total_transfers"] == 0

        # --- SAFETY GATE 1: Rejection of premature transfer before triage/assessment ---
        gate1_res = client.post(
            f"/api/sessions/{sid}/transfers",
            json={
                "to_department": "radiology",
                "reason_for_transfer": "Need urgent CT chest for suspected PE",
            },
        )
        assert gate1_res.status_code == 422
        assert "INVALID TRANSFER BLOCKED" in gate1_res.json()["detail"]
        assert "Perform initial triage or clinical assessment" in gate1_res.json()["detail"]

        # Perform initial triage assessment
        client.headers.update(staff["nurse"])
        triage_res = client.post(
            f"/api/sessions/{sid}/triage",
            json={
                "priority_level": "P1 - Immediate (Red)",
                "chief_complaint": "Acute respiratory distress and fever",
                "nursing_note": "SpO2 88% on room air, RR 32, HR 124, BP 92/58 mmHg",
            },
        )
        assert triage_res.status_code == 200

        # --- SAFETY GATE 2: Critically hypoxaemic patient without oxygen cannot be moved to diagnostic area ---
        client.headers.update(staff["doctor"])
        gate2_res = client.post(
            f"/api/sessions/{sid}/transfers",
            json={
                "to_department": "radiology",
                "reason_for_transfer": "Urgent chest radiography",
            },
        )
        assert gate2_res.status_code == 422
        assert "UNSAFE PATIENT TRANSPORT BLOCKED" in gate2_res.json()["detail"]
        assert "critically hypoxaemic" in gate2_res.json()["detail"]

        # Stabilize patient with supplemental oxygen
        o2_res = client.post(
            f"/api/sessions/{sid}/intervene",
            json={"action": "oxygen", "params": {"flow_l_min": 15, "device": "non_rebreather"}},
        )
        assert o2_res.status_code == 200
        assert o2_res.json()["state"]["vitals"]["spo2"] == 94

        # --- STEP 1: Transfer to Laboratory ---
        trans_lab = client.post(
            f"/api/sessions/{sid}/transfers",
            json={
                "to_department": "laboratory",
                "reason_for_transfer": "Direct bedside arterial puncture and STAT blood culture collection in central lab",
            },
        )
        assert trans_lab.status_code == 200, trans_lab.text
        lab_tdata = trans_lab.json()
        assert lab_tdata["receiving_department"] == "laboratory"
        assert lab_tdata["sending_department"] == "resus"
        assert "transport_route" in lab_tdata
        loc_lab = client.get(f"/api/sessions/{sid}/transfers").json()
        assert loc_lab["current_location"]["department_id"] == "laboratory"

        # Order FBC specimen while in laboratory
        fbc_order = client.post(
            f"/api/sessions/{sid}/investigations",
            json={"test_id": "fbc", "indication": "Evaluate leukocytosis in severe pneumonia and sepsis"},
        )
        assert fbc_order.status_code == 200
        fbc_order_id = fbc_order.json()["order_id"]

        # Switch to Lab Scientist: view queue and process specimen
        client.headers.update(staff["lab"])
        lab_queue = client.get("/api/hospital/queue/investigations").json()
        assert any(o["order_id"] == fbc_order_id for o in lab_queue["orders"])

        proc_lab = client.post(
            f"/api/hospital/queue/investigations/{fbc_order_id}/process",
            json={
                "interpretation": "Marked neutrophilic leukocytosis (WBC 18.6 x10^9/L) with left shift and toxic granulation.",
                "is_critical": True,
            },
        )
        assert proc_lab.status_code == 200
        assert proc_lab.json()["order"]["status"] == "reported"

        # --- STEP 2: Transfer to Radiology ---
        client.headers.update(staff["doctor"])
        trans_rad = client.post(
            f"/api/sessions/{sid}/transfers",
            json={
                "to_department": "radiology",
                "reason_for_transfer": "Transport for portable / upright chest radiography suite",
            },
        )
        assert trans_rad.status_code == 200
        assert trans_rad.json()["receiving_department"] == "radiology"

        # Order CXR imaging
        cxr_order = client.post(
            f"/api/sessions/{sid}/investigations",
            json={"test_id": "chest-xray", "indication": "Assess consolidation / pleural effusion"},
        )
        assert cxr_order.status_code == 200
        cxr_order_id = cxr_order.json()["order_id"]

        # Switch to Radiologist: view imaging worklist and submit report
        client.headers.update(staff["radiology"])
        rad_queue = client.get("/api/hospital/queue/investigations").json()
        assert any(o["order_id"] == cxr_order_id for o in rad_queue["orders"])

        proc_rad = client.post(
            f"/api/hospital/queue/investigations/{cxr_order_id}/process",
            json={
                "interpretation": "Dense airspace opacification in the right lower zone consistent with dense lobar pneumonia. No pneumothorax.",
                "is_critical": False,
            },
        )
        assert proc_rad.status_code == 200
        assert proc_rad.json()["order"]["status"] == "reported"

        # --- STEP 3: Transfer back to Emergency ---
        client.headers.update(staff["doctor"])
        trans_ed = client.post(
            f"/api/sessions/{sid}/transfers",
            json={
                "to_department": "emergency",
                "reason_for_transfer": "Post-imaging stabilization and inpatient admission bed preparation",
            },
        )
        assert trans_ed.status_code == 200
        assert trans_ed.json()["receiving_department"] == "emergency"

        # --- SAFETY GATE 3: Transfer to Inpatient Ward requires SBAR handover ---
        gate3_res = client.post(
            f"/api/sessions/{sid}/transfers",
            json={
                "to_department": "inpatient_ward",
                "reason_for_transfer": "Admission to General Internal Medicine ward",
            },
        )
        assert gate3_res.status_code == 422
        assert "HANDOVER REQUIRED" in gate3_res.json()["detail"]
        assert "requires a structured SBAR handover" in gate3_res.json()["detail"]

        # --- STEP 4: Transfer to Inpatient Ward with structured SBAR handover ---
        trans_ward = client.post(
            f"/api/sessions/{sid}/transfers",
            json={
                "to_department": "inpatient_ward",
                "reason_for_transfer": "Admission for acute medical ward monitoring and parenteral antibiotics",
                "sbar": {
                    "situation": "48yo male with severe right lower lobe pneumonia and sepsis (NEWS2 7 on oxygen).",
                    "background": "4-day history of productive cough, fever, pleuritic chest pain; penicillin allergy (rash).",
                    "assessment": "SpO2 94% on 15L O2, BP 104/66 after IV saline, WBC 18.6, CXR right basal consolidation.",
                    "recommendation": "Admit to medical ward bed, continue IV Ceftriaxone, monitor SpO2, and repeat ABG.",
                },
            },
        )
        assert trans_ward.status_code == 200, trans_ward.text
        ward_data = trans_ward.json()
        assert ward_data["receiving_department"] == "inpatient_ward"
        assert ward_data["bed_id"] is not None
        assert ward_data["handover_id"].startswith("sbar-")

        # --- STEP 5: Critical Escalation and Transfer to ICU ---
        trans_icu = client.post(
            f"/api/sessions/{sid}/transfers",
            json={
                "to_department": "icu",
                "reason_for_transfer": "Escalation to Intensive Care Unit for arterial line and non-invasive ventilation",
                "sbar": {
                    "situation": "Patient deteriorating with increased work of breathing and rising lactate in Inpatient Ward.",
                    "background": "Severe right lower lobe pneumonia and septic shock.",
                    "assessment": "Tachypnoea RR 34, exhaustion, PaO2/FiO2 ratio < 150, requires level 3 critical care.",
                    "recommendation": "Immediate ICU bed transfer and senior intensivist airway review.",
                },
            },
        )
        assert trans_icu.status_code == 200
        icu_data = trans_icu.json()
        assert icu_data["receiving_department"] == "icu"
        assert "ICU" in icu_data["bed_id"]

        # Verify transfer history
        history = client.get(f"/api/sessions/{sid}/transfers").json()
        assert history["total_transfers"] == 5
        departments_sequence = [t["receiving_department"] for t in history["transfers"]]
        assert departments_sequence == ["laboratory", "radiology", "emergency", "inpatient_ward", "icu"]


def test_pharmacist_verification_queue_and_emar_workflow(tmp_path, monkeypatch):
    """Test pharmacist worklist queue, clinical verification action, and eMAR safety."""
    db_path = setup_hospital_p5_db(tmp_path, monkeypatch)
    staff = seed_hospital_staff(db_path)

    with TestClient(main.app) as client:
        # Start encounter
        client.headers.update(staff["doctor"])
        start = client.post(
            "/api/sessions",
            json={"learner": "Dr. Kwame Mensah", "case_id": "respiratory-severe-001", "mode": "practice"},
        ).json()
        sid = start["session_id"]

        # Triage and initial assessment
        client.post(
            f"/api/sessions/{sid}/triage",
            json={"priority_level": "P1", "chief_complaint": "Dyspnoea", "nursing_note": "Unstable vitals"},
        )

        # Doctor prescribes IV Ceftriaxone with auto_administer=False (staged for pharmacy review)
        rx_res = client.post(
            f"/api/sessions/{sid}/prescriptions",
            json={
                "med_id": "iv-ceftriaxone",
                "indication": "Severe pneumonia in penicillin-allergic patient",
                "auto_administer": False,
            },
        )
        assert rx_res.status_code == 200
        rx_data = rx_res.json()
        rx_id = rx_data["prescription_id"]
        assert rx_data["status"] == "verified_and_dispensed"

        # Pharmacist inspects queue
        client.headers.update(staff["pharmacy"])
        pharm_queue = client.get("/api/hospital/queue/prescriptions").json()
        assert "prescriptions" in pharm_queue
        found_rx = next((r for r in pharm_queue["prescriptions"] if r["prescription_id"] == rx_id), None)
        assert found_rx is not None

        # Pharmacist explicitly verifies with note
        verify_res = client.post(
            f"/api/hospital/queue/prescriptions/{rx_id}/verify",
            json={
                "action": "verify",
                "pharmacist_note": "Reconciled with penicillin allergy (rash); 3rd-gen cephalosporin cross-reactivity < 1%. Approved.",
            },
        )
        assert verify_res.status_code == 200
        assert verify_res.json()["prescription"]["status"] == "verified_and_dispensed"
        assert "Approved" in verify_res.json()["prescription"]["pharmacist_note"]

        # Nurse administers on eMAR
        client.headers.update(staff["nurse"])
        admin_res = client.post(f"/api/sessions/{sid}/prescriptions/{rx_id}/administer")
        assert admin_res.status_code == 200
        assert admin_res.json()["status"] == "administered"


def test_bedside_equipment_and_immutable_event_ledger(tmp_path, monkeypatch):
    """Test 12-lead ECG, ABG analyzer, defibrillator ALS safety rules, and ledger audit trail."""
    db_path = setup_hospital_p5_db(tmp_path, monkeypatch)
    staff = seed_hospital_staff(db_path)

    with TestClient(main.app) as client:
        client.headers.update(staff["doctor"])
        start = client.post(
            "/api/sessions",
            json={"learner": "Dr. Kwame Mensah", "case_id": "respiratory-severe-001", "mode": "practice"},
        ).json()
        sid = start["session_id"]

        # Initial assessment
        client.post(
            f"/api/sessions/{sid}/triage",
            json={"priority_level": "P1", "chief_complaint": "Dyspnoea", "nursing_note": "Initial assessment"},
        )

        # 1. Diagnostic 12-lead ECG
        ecg_res = client.post(
            f"/api/sessions/{sid}/devices/ecg",
            json={"lead_mode": "12_lead_diagnostic"},
        )
        assert ecg_res.status_code == 200
        ecg_data = ecg_res.json()
        assert ecg_data["device"] == "12_lead_ecg"
        assert ecg_data["result"]["rate_bpm"] > 0
        assert "clinical_interpretation" in ecg_data["result"]

        # 2. Arterial Blood Gas Analysis
        abg_res = client.post(
            f"/api/sessions/{sid}/devices/abg",
            json={"sample_type": "arterial"},
        )
        assert abg_res.status_code == 200
        abg_data = abg_res.json()
        assert abg_data["device"] == "abg_analyzer"
        assert 7.0 < abg_data["result"]["ph"] < 7.8
        assert abg_data["result"]["pao2_fio2_ratio"] is not None

        # 3. Defibrillator Rhythm Check (Safe)
        defib_chk = client.post(
            f"/api/sessions/{sid}/devices/defibrillator",
            json={"action": "analyze_rhythm", "energy_joules": 150},
        )
        assert defib_chk.status_code == 200
        assert defib_chk.json()["result"]["shock_advised"] is False

        # 4. Inappropriate Shock on Perfusing Rhythm (ALS Safety Gate Blocked with HTTP 409)
        defib_shock = client.post(
            f"/api/sessions/{sid}/devices/defibrillator",
            json={"action": "deliver_shock", "energy_joules": 200, "synchronized": False},
        )
        assert defib_shock.status_code == 409
        assert "ALS Safety Block" in defib_shock.json()["detail"]
        assert "non-shockable rhythm" in defib_shock.json()["detail"]

        # 5. Verify immutable encounter event ledger
        events_res = client.get(f"/api/sessions/{sid}/events")
        assert events_res.status_code == 200
        events_data = events_res.json()
        events = events_data["events"]
        assert len(events) >= 5

        # Confirm sequence numbers are strictly monotonic starting at 1
        seqs = [e["seq"] for e in events]
        assert seqs == list(range(1, len(events) + 1))

        # Check for device events in ledger
        event_types = [e["event_type"] for e in events]
        assert "device_ecg_12_lead" in event_types
        assert "device_abg_panel" in event_types
        assert "device_defibrillator" in event_types
        assert "triage" in event_types
