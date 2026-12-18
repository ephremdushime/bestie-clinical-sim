"""Connected Hospital Department Graph and Multi-Department Patient Transfer Engine.

Phase 1 Milestone 4 of the Bestie Virtual Teaching Hospital engineering protocol.

Implements:
  * Complete 23-department virtual teaching hospital catalogue (Part VII Section 9) with
    rooms, equipment availability, assigned staff roles, acuity levels, and transport graph.
  * Multi-hop patient transfer engine (Section 9.1, 9.2, and Part IX Section 11.3) that moves
    an active encounter across departments (e.g. Emergency -> Laboratory -> Radiology ->
    Emergency -> Inpatient Ward -> ICU) without losing clinical history, vitals, findings,
    investigation orders, or eMAR records.
  * Clinical transport safety gates:
      1. Blocks transferring a patient before any initial triage or clinical assessment.
      2. Blocks transporting a critically hypoxaemic patient (SpO2 < 90% without oxygen)
         to diagnostic/non-resuscitation departments.
      3. Requires a structured SBAR handover (inline or linked `handover_id`) when
         transferring to inpatient, surgical, obstetric, paediatric, or ICU departments.
  * Appends every transfer as an immutable `patient_transfer` event in `encounter_events`.
"""
from __future__ import annotations

import json
import secrets
import sqlite3
from collections import deque
from datetime import datetime, timezone
from typing import Any

import encounter_ledger
import simulation
from agents import calculate_news2
from identity import write_audit_event


class DepartmentTransferError(ValueError):
    """Raised when a transfer violates clinical safety gates or hospital topology."""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


HOSPITAL_DEPARTMENTS: dict[str, dict[str, Any]] = {
    "entrance_reception": {
        "department_id": "entrance_reception",
        "name": "Main Entrance & Central Reception",
        "zone": "ambulatory_front",
        "acuity_level": "non_clinical",
        "vr_scene_key": "reception",
        "rooms": ["Main Lobby", "Registration Desk 1", "Registration Desk 2"],
        "equipment_available": ["wheelchair_bay", "patient_checkin_kiosk"],
        "assigned_staff_roles": ["hospital_admin", "nurse"],
        "connected_to": ["waiting_area", "triage", "corridor_main"],
    },
    "waiting_area": {
        "department_id": "waiting_area",
        "name": "Outpatient & Emergency Waiting Area",
        "zone": "ambulatory_front",
        "acuity_level": "low",
        "vr_scene_key": "waiting",
        "rooms": ["General Waiting Hall", "Paediatric Waiting Corner"],
        "equipment_available": ["vital_signs_kiosk", "wheelchair_bay"],
        "assigned_staff_roles": ["nurse"],
        "connected_to": ["entrance_reception", "triage", "consultation", "corridor_main"],
    },
    "triage": {
        "department_id": "triage",
        "name": "Emergency Triage & Initial Assessment",
        "zone": "emergency_wing",
        "acuity_level": "moderate",
        "vr_scene_key": "triage",
        "rooms": ["Triage Bay 1", "Triage Bay 2"],
        "equipment_available": ["pulse_oximeter", "bp_cuff", "thermometer", "glucometer", "ecg_12lead"],
        "assigned_staff_roles": ["nurse", "medical_student", "nursing_student"],
        "connected_to": ["entrance_reception", "waiting_area", "emergency", "resus", "consultation", "examination", "corridor_main"],
    },
    "consultation": {
        "department_id": "consultation",
        "name": "Outpatient Consultation Rooms",
        "zone": "ambulatory_clinics",
        "acuity_level": "low",
        "vr_scene_key": "consultation",
        "rooms": ["Consultation Room 1", "Consultation Room 2", "Consultation Room 3"],
        "equipment_available": ["stethoscope", "bp_cuff", "thermometer", "pulse_oximeter", "wall_diagnostic_set"],
        "assigned_staff_roles": ["doctor", "medical_student", "nurse"],
        "connected_to": ["waiting_area", "triage", "examination", "laboratory", "radiology", "pharmacy", "corridor_main"],
    },
    "examination": {
        "department_id": "examination",
        "name": "Clinical Examination Suites",
        "zone": "ambulatory_clinics",
        "acuity_level": "low_to_moderate",
        "vr_scene_key": "examination",
        "rooms": ["Exam Suite A", "Exam Suite B"],
        "equipment_available": ["stethoscope", "bp_cuff", "pulse_oximeter", "thermometer", "wall_diagnostic_set", "ultrasound_fast"],
        "assigned_staff_roles": ["doctor", "medical_student", "nursing_student", "nurse"],
        "connected_to": ["consultation", "triage", "laboratory", "radiology", "inpatient_ward", "corridor_main"],
    },
    "emergency": {
        "department_id": "emergency",
        "name": "Emergency Department (Acute Assessment)",
        "zone": "emergency_wing",
        "acuity_level": "high",
        "vr_scene_key": "resus",
        "rooms": ["ED Acute Bay 1", "ED Acute Bay 2", "ED Observation Bay"],
        "equipment_available": [
            "patient_monitor", "oxygen_delivery", "iv_pole", "infusion_pump", "crash_cart",
            "defibrillator", "ecg_12lead", "abg_analyser", "ultrasound_fast", "suction",
        ],
        "assigned_staff_roles": ["doctor", "senior_doctor", "nurse", "medical_student", "nursing_student"],
        "connected_to": [
            "triage", "resus", "nurses_station", "laboratory", "radiology", "pharmacy",
            "inpatient_ward", "internal_medicine", "surgery", "icu", "operating_theatre",
            "maternity", "paediatrics", "corridor_main",
        ],
    },
    "resus": {
        "department_id": "resus",
        "name": "Emergency Resuscitation Bay",
        "zone": "emergency_wing",
        "acuity_level": "critical",
        "vr_scene_key": "resus",
        "rooms": ["Resus Bay 01", "Resus Bay 02", "Resus Bay 03", "Resus Bay 04", "Resus Bay 05"],
        "equipment_available": [
            "patient_monitor", "oxygen_delivery", "iv_pole", "infusion_pump", "crash_cart",
            "defibrillator", "ecg_12lead", "abg_analyser", "ventilator", "ultrasound_fast",
            "mayo_stand", "suction",
        ],
        "assigned_staff_roles": ["senior_doctor", "doctor", "nurse", "medical_student", "nursing_student"],
        "connected_to": [
            "triage", "emergency", "nurses_station", "laboratory", "radiology", "icu",
            "operating_theatre", "inpatient_ward", "internal_medicine", "surgery",
            "maternity", "paediatrics", "corridor_main",
        ],
    },
    "nurses_station": {
        "department_id": "nurses_station",
        "name": "Central Nurses' Station & Telemetry Hub",
        "zone": "central_core",
        "acuity_level": "clinical_support",
        "vr_scene_key": "nurses_station",
        "rooms": ["Central Telemetry Desk", "Medication Preparation Room"],
        "equipment_available": ["central_telemetry_monitor", "emar_cart", "emergency_medication_tray"],
        "assigned_staff_roles": ["nurse", "nursing_student", "doctor"],
        "connected_to": [
            "emergency", "resus", "inpatient_ward", "internal_medicine", "surgery",
            "icu", "pharmacy", "staff_area", "corridor_main",
        ],
    },
    "inpatient_ward": {
        "department_id": "inpatient_ward",
        "name": "General Inpatient Medical-Surgical Ward",
        "zone": "inpatient_tower",
        "acuity_level": "moderate",
        "vr_scene_key": "medical",
        "rooms": ["Ward Bay A", "Ward Bay B", "Side Isolation Room 1"],
        "equipment_available": [
            "patient_monitor", "oxygen_delivery", "iv_pole", "infusion_pump",
            "stethoscope", "bp_cuff", "pulse_oximeter", "thermometer",
        ],
        "assigned_staff_roles": ["doctor", "nurse", "medical_student", "nursing_student", "pharmacist"],
        "connected_to": [
            "emergency", "resus", "nurses_station", "internal_medicine", "surgery",
            "icu", "laboratory", "radiology", "pharmacy", "physiotherapy", "corridor_main",
        ],
    },
    "internal_medicine": {
        "department_id": "internal_medicine",
        "name": "Acute Internal Medicine Ward",
        "zone": "inpatient_tower",
        "acuity_level": "moderate_to_high",
        "vr_scene_key": "medical",
        "rooms": ["Bed 11", "Bed 12", "Bed 13", "Bed 14"],
        "equipment_available": [
            "patient_monitor", "oxygen_delivery", "iv_pole", "infusion_pump",
            "ecg_12lead", "glucometer", "abg_analyser",
        ],
        "assigned_staff_roles": ["senior_doctor", "doctor", "nurse", "medical_student", "pharmacist"],
        "connected_to": [
            "emergency", "resus", "inpatient_ward", "nurses_station", "icu",
            "laboratory", "radiology", "pharmacy", "physiotherapy", "corridor_main",
        ],
    },
    "icu": {
        "department_id": "icu",
        "name": "Intensive Care Unit (ICU / HDU)",
        "zone": "critical_care",
        "acuity_level": "critical",
        "vr_scene_key": "icu",
        "rooms": ["ICU Bed 01", "ICU Bed 02"],
        "equipment_available": [
            "patient_monitor", "ventilator", "oxygen_delivery", "infusion_pump",
            "syringe_pump", "crash_cart", "defibrillator", "abg_analyser",
            "ecg_12lead", "ultrasound_fast", "suction",
        ],
        "assigned_staff_roles": ["senior_doctor", "doctor", "nurse", "pharmacist"],
        "connected_to": [
            "emergency", "resus", "operating_theatre", "recovery", "inpatient_ward",
            "internal_medicine", "surgery", "laboratory", "radiology", "nurses_station", "corridor_main",
        ],
    },
    "operating_theatre": {
        "department_id": "operating_theatre",
        "name": "Operating Theatre Complex",
        "zone": "perioperative",
        "acuity_level": "critical",
        "vr_scene_key": "surgery",
        "rooms": ["Operating Theatre 1 (General/Trauma)", "Operating Theatre 2 (Obstetric/Emergency)"],
        "equipment_available": [
            "anaesthesia_ventilator", "patient_monitor", "scialytic_surgical_lamp",
            "mayo_stand", "surgical_instruments", "defibrillator", "suction", "infusion_pump",
        ],
        "assigned_staff_roles": ["senior_doctor", "doctor", "nurse"],
        "connected_to": ["emergency", "resus", "surgery", "maternity", "recovery", "icu", "corridor_main"],
    },
    "recovery": {
        "department_id": "recovery",
        "name": "Post-Anaesthesia Care Unit (Recovery Room)",
        "zone": "perioperative",
        "acuity_level": "high",
        "vr_scene_key": "icu",
        "rooms": ["PACU Bay 1", "PACU Bay 2"],
        "equipment_available": ["patient_monitor", "oxygen_delivery", "iv_pole", "infusion_pump", "suction", "crash_cart"],
        "assigned_staff_roles": ["nurse", "doctor", "senior_doctor"],
        "connected_to": ["operating_theatre", "icu", "surgery", "inpatient_ward", "maternity", "corridor_main"],
    },
    "laboratory": {
        "department_id": "laboratory",
        "name": "Central Clinical Pathology & Haematology Laboratory",
        "zone": "diagnostics",
        "acuity_level": "diagnostic",
        "vr_scene_key": "laboratory",
        "rooms": ["Specimen Reception", "Haematology & Biochemistry Bench", "Microbiology & Blood Bank"],
        "equipment_available": ["abg_analyser", "haematology_analyser", "biochemistry_analyser", "blood_bank_refrigerator"],
        "assigned_staff_roles": ["lab_scientist"],
        "connected_to": [
            "emergency", "resus", "consultation", "examination", "inpatient_ward",
            "internal_medicine", "icu", "radiology", "corridor_main",
        ],
    },
    "radiology": {
        "department_id": "radiology",
        "name": "Diagnostic Radiology & Medical Imaging",
        "zone": "diagnostics",
        "acuity_level": "diagnostic",
        "vr_scene_key": "radiology",
        "rooms": ["Imaging Suite 01 (X-Ray/Ultrasound)", "CT/MRI Suite 02", "PACS Reporting Room"],
        "equipment_available": ["pacs_workstation", "xray_gantry", "ct_scanner", "ultrasound_fast", "oxygen_delivery", "patient_monitor"],
        "assigned_staff_roles": ["radiologist", "nurse", "doctor"],
        "connected_to": [
            "emergency", "resus", "consultation", "examination", "inpatient_ward",
            "internal_medicine", "icu", "surgery", "laboratory", "corridor_main",
        ],
    },
    "pharmacy": {
        "department_id": "pharmacy",
        "name": "Hospital Pharmacy & Clinical Dispensary",
        "zone": "clinical_support",
        "acuity_level": "clinical_support",
        "vr_scene_key": "pharmacy",
        "rooms": ["Inpatient Verification Dispensary", "Sterile IV Admixture Room"],
        "equipment_available": ["formulary_verification_terminal", "controlled_drug_safe"],
        "assigned_staff_roles": ["pharmacist"],
        "connected_to": ["emergency", "consultation", "nurses_station", "inpatient_ward", "internal_medicine", "corridor_main"],
    },
    "maternity": {
        "department_id": "maternity",
        "name": "Maternity & High-Risk Obstetrics Unit",
        "zone": "womens_and_childrens",
        "acuity_level": "high",
        "vr_scene_key": "obs",
        "rooms": ["Obs Bed 05", "Obs Bed 06", "Obs Bed 07", "Labour & Delivery Suite"],
        "equipment_available": [
            "ctg_monitor", "patient_monitor", "ultrasound_fast", "oxygen_delivery",
            "iv_pole", "infusion_pump", "infant_warmer", "crash_cart",
        ],
        "assigned_staff_roles": ["senior_doctor", "doctor", "nurse", "medical_student"],
        "connected_to": ["emergency", "resus", "operating_theatre", "recovery", "neonatal", "inpatient_ward", "icu", "corridor_main"],
    },
    "paediatrics": {
        "department_id": "paediatrics",
        "name": "Paediatric Acute Care Unit",
        "zone": "womens_and_childrens",
        "acuity_level": "high",
        "vr_scene_key": "peds",
        "rooms": ["Peds Bed 08", "Peds Bed 09", "Peds Bed 10"],
        "equipment_available": [
            "patient_monitor", "pulse_oximeter", "oxygen_delivery", "infant_warmer",
            "iv_pole", "syringe_pump", "glucometer",
        ],
        "assigned_staff_roles": ["senior_doctor", "doctor", "nurse", "medical_student", "nursing_student"],
        "connected_to": ["emergency", "resus", "triage", "neonatal", "icu", "laboratory", "radiology", "corridor_main"],
    },
    "neonatal": {
        "department_id": "neonatal",
        "name": "Neonatal Care Unit (NICU)",
        "zone": "womens_and_childrens",
        "acuity_level": "critical",
        "vr_scene_key": "peds",
        "rooms": ["NICU Incubator Bay 1", "NICU Radiant Warmer Bay 2"],
        "equipment_available": ["infant_warmer", "patient_monitor", "ventilator", "pulse_oximeter", "syringe_pump", "oxygen_delivery"],
        "assigned_staff_roles": ["senior_doctor", "doctor", "nurse"],
        "connected_to": ["maternity", "paediatrics", "operating_theatre", "icu", "corridor_main"],
    },
    "surgery": {
        "department_id": "surgery",
        "name": "General & Trauma Surgery Ward",
        "zone": "inpatient_tower",
        "acuity_level": "moderate_to_high",
        "vr_scene_key": "surgery",
        "rooms": ["Surgical Bed 01", "Surgical Bed 02"],
        "equipment_available": [
            "patient_monitor", "oxygen_delivery", "iv_pole", "infusion_pump",
            "mayo_stand", "suction", "wound_dressing_trolley",
        ],
        "assigned_staff_roles": ["senior_doctor", "doctor", "nurse", "medical_student"],
        "connected_to": ["emergency", "resus", "operating_theatre", "recovery", "icu", "inpatient_ward", "radiology", "physiotherapy", "corridor_main"],
    },
    "physiotherapy": {
        "department_id": "physiotherapy",
        "name": "Physiotherapy & Functional Rehabilitation",
        "zone": "rehabilitation",
        "acuity_level": "low",
        "vr_scene_key": "physiotherapy",
        "rooms": ["Rehab Gym", "Cardiopulmonary Rehab Bay"],
        "equipment_available": ["pulse_oximeter", "bp_cuff", "parallel_bars", "spirometer"],
        "assigned_staff_roles": ["nurse", "doctor", "medical_student"],
        "connected_to": ["inpatient_ward", "internal_medicine", "surgery", "consultation", "corridor_main"],
    },
    "staff_area": {
        "department_id": "staff_area",
        "name": "Multidisciplinary Staff & Handover Room",
        "zone": "central_core",
        "acuity_level": "non_clinical",
        "vr_scene_key": "staff_area",
        "rooms": ["MDT Handover Room", "On-Call Clinician Office"],
        "equipment_available": ["pacs_workstation", "ehr_workstation"],
        "assigned_staff_roles": ["senior_doctor", "doctor", "nurse", "educator", "clinical_supervisor"],
        "connected_to": ["nurses_station", "corridor_main"],
    },
    "corridor_main": {
        "department_id": "corridor_main",
        "name": "Main Hospital Transport Corridor & Lifts",
        "zone": "transport_spine",
        "acuity_level": "transport",
        "vr_scene_key": "corridor",
        "rooms": ["Ground Floor Emergency Corridor", "Diagnostic Link Corridor", "Critical Care Lift Lobby"],
        "equipment_available": ["transport_trolley", "portable_oxygen_cylinder", "transport_monitor"],
        "assigned_staff_roles": ["nurse", "doctor", "medical_student"],
        "connected_to": [
            "entrance_reception", "waiting_area", "triage", "consultation", "examination",
            "emergency", "resus", "nurses_station", "inpatient_ward", "internal_medicine",
            "icu", "operating_theatre", "recovery", "laboratory", "radiology", "pharmacy",
            "maternity", "paediatrics", "neonatal", "surgery", "physiotherapy", "staff_area",
        ],
    },
}

DEPARTMENT_ALIASES: dict[str, str] = {
    "ed": "emergency",
    "er": "emergency",
    "emergency_department": "emergency",
    "resuscitation": "resus",
    "ward": "inpatient_ward",
    "medical": "internal_medicine",
    "acute_medical": "internal_medicine",
    "obs": "maternity",
    "obstetrics": "maternity",
    "peds": "paediatrics",
    "pediatrics": "paediatrics",
    "nicu": "neonatal",
    "rad": "radiology",
    "imaging": "radiology",
    "lab": "laboratory",
    "ot": "operating_theatre",
    "theatre": "operating_theatre",
    "pacu": "recovery",
    "reception": "entrance_reception",
    "corridor": "corridor_main",
}

BED_DEPARTMENT_MAP: dict[str, str] = {
    "resus": "resus",
    "emergency": "resus",
    "internal_medicine": "medical",
    "inpatient_ward": "medical",
    "surgery": "surgery",
    "icu": "icu",
    "maternity": "obs",
    "paediatrics": "peds",
    "radiology": "rad",
}

DIAGNOSTIC_NON_RESUS_DEPARTMENTS: set[str] = {
    "laboratory",
    "radiology",
    "physiotherapy",
    "waiting_area",
    "entrance_reception",
    "pharmacy",
}

INPATIENT_SBAR_REQUIRED_DEPARTMENTS: set[str] = {
    "inpatient_ward",
    "internal_medicine",
    "icu",
    "operating_theatre",
    "recovery",
    "surgery",
    "maternity",
    "paediatrics",
    "neonatal",
}


def resolve_department_id(raw_dept: str) -> str:
    cleaned = (raw_dept or "").strip().lower().replace("-", "_").replace(" ", "_")
    cleaned = DEPARTMENT_ALIASES.get(cleaned, cleaned)
    if cleaned not in HOSPITAL_DEPARTMENTS:
        raise DepartmentTransferError(f"Unknown hospital department '{raw_dept}'.")
    return cleaned


def compute_transport_route(from_dept: str, to_dept: str) -> list[str]:
    """Compute the shortest connected hospital transport route between two departments via BFS."""
    src = resolve_department_id(from_dept)
    dst = resolve_department_id(to_dept)
    if src == dst:
        return [src]
    queue: deque[list[str]] = deque([[src]])
    visited = {src}
    while queue:
        path = queue.popleft()
        last = path[-1]
        for neighbor in HOSPITAL_DEPARTMENTS[last]["connected_to"]:
            if neighbor == dst:
                return path + [dst]
            if neighbor not in visited and neighbor in HOSPITAL_DEPARTMENTS:
                visited.add(neighbor)
                queue.append(path + [neighbor])
    return [src, "corridor_main", dst]


def init_department_transfer_schema(db: sqlite3.Connection) -> None:
    """Create the patient_transfers table and add current_department/current_room columns to sessions."""
    db.execute(
        """CREATE TABLE IF NOT EXISTS patient_transfers (
             transfer_id TEXT PRIMARY KEY,
             session_id INTEGER NOT NULL,
             institution_id TEXT,
             case_id TEXT NOT NULL,
             transfer_seq INTEGER NOT NULL,
             sending_department TEXT NOT NULL,
             receiving_department TEXT NOT NULL,
             room_id TEXT,
             bed_id TEXT,
             transport_route_json TEXT NOT NULL,
             reason_for_transfer TEXT NOT NULL,
             patient_status_json TEXT NOT NULL,
             outstanding_investigations_json TEXT NOT NULL,
             active_treatments_json TEXT NOT NULL,
             handover_id TEXT,
             handover_summary_json TEXT NOT NULL,
             responsible_personnel_json TEXT NOT NULL,
             created_at TEXT NOT NULL,
             UNIQUE(session_id, transfer_seq)
           )"""
    )
    db.execute(
        """CREATE INDEX IF NOT EXISTS idx_patient_transfers_session_seq
           ON patient_transfers(session_id, transfer_seq)"""
    )
    has_sessions = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='sessions'"
    ).fetchone()
    if has_sessions:
        cols = {row[1] for row in db.execute("PRAGMA table_info(sessions)").fetchall()}
        if "current_department" not in cols:
            db.execute("ALTER TABLE sessions ADD COLUMN current_department TEXT NOT NULL DEFAULT 'resus'")
        if "current_room" not in cols:
            db.execute("ALTER TABLE sessions ADD COLUMN current_room TEXT")


def list_hospital_departments(
    db: sqlite3.Connection | None = None,
    *,
    institution_id: str | None = None,
    allow_all_tenants: bool = False,
) -> list[dict[str, Any]]:
    """Return the complete connected hospital department catalogue with strictly tenant-isolated live bed occupancy."""
    bed_counts: dict[str, dict[str, int]] = {}
    if db is not None:
        has_beds = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='hospital_beds'"
        ).fetchone()
        if has_beds:
            strict_inst = (institution_id or "").strip() or None
            if strict_inst:
                from hospital_workflows import ensure_institution_hospital_seeded
                ensure_institution_hospital_seeded(db, strict_inst)
                rows = db.execute(
                    "SELECT department_id, status FROM hospital_beds WHERE institution_id=?",
                    (strict_inst,),
                ).fetchall()
            elif allow_all_tenants:
                rows = db.execute(
                    "SELECT department_id, status FROM hospital_beds WHERE institution_id IS NOT NULL"
                ).fetchall()
            else:
                rows = []
            for r in rows:
                try:
                    canonical = resolve_department_id(r[0])
                except DepartmentTransferError:
                    canonical = r[0]
                bucket = bed_counts.setdefault(canonical, {"total_beds": 0, "available_beds": 0, "occupied_beds": 0})
                bucket["total_beds"] += 1
                if r[1] == "available":
                    bucket["available_beds"] += 1
                else:
                    bucket["occupied_beds"] += 1

    out: list[dict[str, Any]] = []
    for dept_id, meta in HOSPITAL_DEPARTMENTS.items():
        counts = bed_counts.get(dept_id, {"total_beds": 0, "available_beds": 0, "occupied_beds": 0})
        out.append({**meta, "bed_capacity": counts})
    return out


def get_session_location(db: sqlite3.Connection, session_id: int) -> dict[str, Any]:
    """Return the patient's current department, room, and transfer count for an encounter."""
    init_department_transfer_schema(db)
    s = db.execute("SELECT current_department, current_room FROM sessions WHERE id=?", (session_id,)).fetchone()
    raw_dept = (s[0] if s and s[0] else "resus")
    try:
        dept_id = resolve_department_id(raw_dept)
    except DepartmentTransferError:
        dept_id = "resus"
    dept_meta = HOSPITAL_DEPARTMENTS[dept_id]
    room = (s[1] if s and s[1] else dept_meta["rooms"][0])
    count = db.execute("SELECT COUNT(*) FROM patient_transfers WHERE session_id=?", (session_id,)).fetchone()[0]
    return {
        "department_id": dept_id,
        "department_name": dept_meta["name"],
        "zone": dept_meta["zone"],
        "room_id": room,
        "vr_scene_key": dept_meta["vr_scene_key"],
        "equipment_available": dept_meta["equipment_available"],
        "connected_to": dept_meta["connected_to"],
        "transfers_completed": count,
    }


def transfer_patient(
    db: sqlite3.Connection,
    *,
    session_row: sqlite3.Row,
    case: dict[str, Any],
    actor: dict[str, Any],
    to_department: str,
    reason_for_transfer: str,
    room_id: str | None = None,
    target_bed_id: str | None = None,
    handover_id: str | None = None,
    sbar: dict[str, str] | None = None,
    receiving_role: str = "receiving_team",
) -> dict[str, Any]:
    """Validate and execute a structured inter-department patient transfer while preserving full encounter state."""
    init_department_transfer_schema(db)
    sid = int(session_row["id"])
    sess_inst = session_row["institution_id"] if "institution_id" in session_row.keys() else actor.get("institution_id")

    loc = get_session_location(db, sid)
    from_dept = loc["department_id"]
    target_dept = resolve_department_id(to_department)
    if target_dept == from_dept:
        raise DepartmentTransferError(
            f"Patient is already located in '{HOSPITAL_DEPARTMENTS[target_dept]['name']}' ({target_dept})."
        )

    cleaned_reason = (reason_for_transfer or "").strip()
    if len(cleaned_reason) < 5:
        raise DepartmentTransferError("A clinical reason for transfer ('reason_for_transfer', at least 5 characters) is required.")

    events = encounter_ledger.get_events(db, sid)
    scn = simulation.resolve_scenario(case["id"], case)
    st = simulation.replay(scn, events)
    cur = simulation.current_state(scn, st)
    done_interventions = list(st["done"].keys())
    news2 = calculate_news2(cur["vitals"], "oxygen" in done_interventions)

    # Safety Gate 1: Require at least one initial assessment or triage action before transferring
    clinical_events = [
        e for e in events
        if e.get("type") in (
            "triage", "chat", "sim_examine", "sim_intervene",
            "investigation", "prescription", "clinical_note", "emar_administration",
        )
    ]
    if not clinical_events:
        raise DepartmentTransferError(
            "INVALID TRANSFER BLOCKED: Perform initial triage or clinical assessment before transferring the patient between departments."
        )

    # Safety Gate 2: Block transporting a critically hypoxaemic patient without supplemental oxygen to diagnostic/non-resus areas
    spo2 = int(cur["vitals"].get("spo2", 96))
    if target_dept in DIAGNOSTIC_NON_RESUS_DEPARTMENTS and spo2 < 90 and "oxygen" not in done_interventions:
        raise DepartmentTransferError(
            f"UNSAFE PATIENT TRANSPORT BLOCKED: Patient is critically hypoxaemic (SpO2 {spo2}%) without supplemental oxygen. "
            f"Stabilize oxygenation before transporting to '{HOSPITAL_DEPARTMENTS[target_dept]['name']}'."
        )

    # Resolve or create SBAR handover record
    now = utc_now()
    linked_handover_id = handover_id
    handover_summary: dict[str, Any] = {}

    has_handovers_table = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='clinical_handovers'"
    ).fetchone()

    if linked_handover_id and has_handovers_table:
        ho_row = db.execute(
            "SELECT * FROM clinical_handovers WHERE handover_id=? AND session_id=?",
            (linked_handover_id, sid),
        ).fetchone()
        if not ho_row:
            raise LookupError(f"Handover '{linked_handover_id}' not found for session {sid}.")
        handover_summary = {
            "handover_id": ho_row["handover_id"],
            "situation": ho_row["situation"],
            "background": ho_row["background"],
            "assessment": ho_row["assessment"],
            "recommendation": ho_row["recommendation"],
        }
    elif sbar and isinstance(sbar, dict):
        sit = str(sbar.get("situation") or "").strip()
        bg = str(sbar.get("background") or "").strip()
        ass = str(sbar.get("assessment") or "").strip()
        rec = str(sbar.get("recommendation") or "").strip()
        if any(len(x) < 3 for x in (sit, bg, ass, rec)):
            raise DepartmentTransferError("Inline SBAR handover requires non-empty situation, background, assessment, and recommendation.")
        linked_handover_id = "sbar-" + secrets.token_hex(6)
        senior_resp = (
            f"Receiving Team ({HOSPITAL_DEPARTMENTS[target_dept]['name']}): SBAR handover accepted for transfer from "
            f"{HOSPITAL_DEPARTMENTS[from_dept]['name']}. Vitals status: '{cur['status']}' (NEWS2 {news2['total']})."
        )
        if has_handovers_table:
            db.execute(
                """INSERT INTO clinical_handovers(
                     handover_id, session_id, institution_id, case_id, from_department, to_department,
                     recipient_role, situation, background, assessment, recommendation,
                     senior_response, disposition_action, created_at
                   ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    linked_handover_id, sid, sess_inst, case["id"], from_dept, target_dept,
                    receiving_role, sit, bg, ass, rec, senior_resp, "transfer", now,
                ),
            )
        handover_summary = {
            "handover_id": linked_handover_id,
            "situation": sit,
            "background": bg,
            "assessment": ass,
            "recommendation": rec,
        }
        if scn and "escalate" in scn["interventions"] and "escalate" not in st["done"]:
            encounter_ledger.append_event(
                db,
                sid,
                {"at": now, "type": "sim_intervene", "key": "escalate", "label": "Call senior help / SBAR escalation"},
                actor_user_id=actor.get("user_id"),
                actor_role=actor.get("role"),
                department=from_dept,
            )
    elif target_dept in INPATIENT_SBAR_REQUIRED_DEPARTMENTS:
        # Check if session already has a recorded SBAR handover we can link
        existing_ho = (
            db.execute(
                "SELECT * FROM clinical_handovers WHERE session_id=? ORDER BY created_at DESC LIMIT 1",
                (sid,),
            ).fetchone()
            if has_handovers_table
            else None
        )
        if existing_ho:
            linked_handover_id = existing_ho["handover_id"]
            handover_summary = {
                "handover_id": existing_ho["handover_id"],
                "situation": existing_ho["situation"],
                "background": existing_ho["background"],
                "assessment": existing_ho["assessment"],
                "recommendation": existing_ho["recommendation"],
            }
        else:
            raise DepartmentTransferError(
                f"HANDOVER REQUIRED FOR INPATIENT/CRITICAL TRANSFER: Transferring to "
                f"'{HOSPITAL_DEPARTMENTS[target_dept]['name']}' requires a structured SBAR handover "
                "('sbar' or 'handover_id')."
            )
    else:
        handover_summary = {
            "handover_id": None,
            "situation": cleaned_reason,
            "background": f"Inter-department diagnostic/clinical transport from {from_dept} to {target_dept}.",
            "assessment": f"Status '{cur['status']}', NEWS2 {news2['total']}.",
            "recommendation": f"Continue active encounter care in {HOSPITAL_DEPARTMENTS[target_dept]['name']}.",
        }

    # Gather traceable outstanding investigations and active treatments for encounter continuity
    outstanding_investigations: list[dict[str, Any]] = []
    has_inv_table = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='investigation_orders'"
    ).fetchone()
    if has_inv_table:
        inv_rows = db.execute(
            "SELECT order_id, test_id, test_name, category, status, is_critical, result FROM investigation_orders WHERE session_id=? ORDER BY created_at ASC",
            (sid,),
        ).fetchall()
        for r in inv_rows:
            outstanding_investigations.append(
                {
                    "order_id": r["order_id"],
                    "test_id": r["test_id"],
                    "test_name": r["test_name"],
                    "category": r["category"],
                    "status": r["status"],
                    "is_critical": bool(r["is_critical"]),
                    "result": r["result"],
                }
            )

    active_prescriptions: list[dict[str, Any]] = []
    has_rx_table = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='prescriptions'"
    ).fetchone()
    if has_rx_table:
        rx_rows = db.execute(
            "SELECT prescription_id, med_id, medication_name, dose, route, status FROM prescriptions WHERE session_id=? AND status!='blocked_contraindicated' ORDER BY created_at ASC",
            (sid,),
        ).fetchall()
        for r in rx_rows:
            active_prescriptions.append(dict(r))

    active_treatments = {
        "physiological_interventions": done_interventions,
        "medications": active_prescriptions,
    }
    patient_status = {
        "vitals": cur["vitals"],
        "status": cur["status"],
        "stage": cur["stage"],
        "simulated_clock_minutes": cur["clock"],
        "news2": news2,
    }

    # Allocate room and bed in receiving department strictly within the session's own institution (WP-06)
    target_meta = HOSPITAL_DEPARTMENTS[target_dept]
    selected_room = (room_id or "").strip() or target_meta["rooms"][0]
    allocated_bed = (target_bed_id or "").strip() or None
    has_beds_table = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='hospital_beds'"
    ).fetchone()
    bed_dept_code = BED_DEPARTMENT_MAP.get(target_dept)
    if has_beds_table and (allocated_bed or bed_dept_code):
        if not sess_inst:
            raise DepartmentTransferError(
                "Session lacks explicit institutional ownership; hospital bed allocation is blocked."
            )
        from hospital_workflows import ensure_institution_hospital_seeded
        ensure_institution_hospital_seeded(db, sess_inst)
        if allocated_bed:
            bed_owner_row = db.execute(
                "SELECT bed_id FROM hospital_beds WHERE institution_id=? AND bed_id=?",
                (sess_inst, allocated_bed),
            ).fetchone()
            if not bed_owner_row:
                raise DepartmentTransferError(
                    f"Requested target bed '{allocated_bed}' does not exist in your institution."
                )
        elif bed_dept_code:
            bed_row = db.execute(
                "SELECT bed_id FROM hospital_beds WHERE institution_id=? AND department_id=? AND status='available' ORDER BY bed_id LIMIT 1",
                (sess_inst, bed_dept_code),
            ).fetchone()
            if bed_row:
                allocated_bed = bed_row[0]
        if allocated_bed:
            db.execute(
                "UPDATE hospital_beds SET status='available', session_id=NULL, updated_at=? WHERE institution_id=? AND session_id=? AND bed_id!=?",
                (now, sess_inst, sid, allocated_bed),
            )
            db.execute(
                "UPDATE hospital_beds SET status='occupied', session_id=?, case_id=?, updated_at=? WHERE institution_id=? AND bed_id=?",
                (sid, case["id"], now, sess_inst, allocated_bed),
            )

    has_patients_table = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='hospital_patients'"
    ).fetchone()
    if has_patients_table and sess_inst:
        db.execute(
            "UPDATE hospital_patients SET current_department=?, assigned_bed_id=COALESCE(?, assigned_bed_id), updated_at=? WHERE institution_id=? AND case_id=?",
            (target_dept, allocated_bed, now, sess_inst, case["id"]),
        )

    route = compute_transport_route(from_dept, target_dept)
    last_seq_row = db.execute(
        "SELECT COALESCE(MAX(transfer_seq), 0) FROM patient_transfers WHERE session_id=?",
        (sid,),
    ).fetchone()
    next_seq = int(last_seq_row[0]) + 1
    transfer_id = "trf-" + secrets.token_hex(6)
    responsible_personnel = {
        "transferred_by_user_id": actor.get("user_id"),
        "transferred_by_name": actor.get("display_name") or "Clinician",
        "transferred_by_role": actor.get("role") or "medical_student",
        "receiving_role": receiving_role,
        "receiving_staff_roles": target_meta["assigned_staff_roles"],
    }

    db.execute(
        """INSERT INTO patient_transfers(
             transfer_id, session_id, institution_id, case_id, transfer_seq,
             sending_department, receiving_department, room_id, bed_id,
             transport_route_json, reason_for_transfer, patient_status_json,
             outstanding_investigations_json, active_treatments_json,
             handover_id, handover_summary_json, responsible_personnel_json, created_at
           ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            transfer_id,
            sid,
            sess_inst,
            case["id"],
            next_seq,
            from_dept,
            target_dept,
            selected_room,
            allocated_bed,
            json.dumps(route),
            cleaned_reason,
            json.dumps(patient_status),
            json.dumps(outstanding_investigations),
            json.dumps(active_treatments),
            linked_handover_id,
            json.dumps(handover_summary),
            json.dumps(responsible_personnel),
            now,
        ),
    )
    db.execute(
        "UPDATE sessions SET current_department=?, current_room=? WHERE id=?",
        (target_dept, selected_room, sid),
    )

    encounter_ledger.append_event(
        db,
        sid,
        {
            "at": now,
            "type": "patient_transfer",
            "transfer_id": transfer_id,
            "transfer_seq": next_seq,
            "sending_department": from_dept,
            "receiving_department": target_dept,
            "room_id": selected_room,
            "bed_id": allocated_bed,
            "transport_route": route,
            "reason_for_transfer": cleaned_reason,
            "handover_id": linked_handover_id,
            "patient_status": patient_status,
        },
        actor_user_id=actor.get("user_id"),
        actor_role=actor.get("role"),
        department=target_dept,
    )

    write_audit_event(
        db,
        actor_user_id=actor.get("user_id"),
        institution_id=sess_inst,
        action="patient.transferred",
        resource_type="patient_transfer",
        resource_id=transfer_id,
        outcome="success",
        metadata_json=json.dumps(
            {
                "session_id": sid,
                "transfer_seq": next_seq,
                "from": from_dept,
                "to": target_dept,
                "handover_id": linked_handover_id,
            }
        ),
    )

    return {
        "transfer_id": transfer_id,
        "session_id": sid,
        "transfer_seq": next_seq,
        "sending_department": from_dept,
        "sending_department_name": HOSPITAL_DEPARTMENTS[from_dept]["name"],
        "receiving_department": target_dept,
        "receiving_department_name": target_meta["name"],
        "room_id": selected_room,
        "bed_id": allocated_bed,
        "transport_route": route,
        "reason_for_transfer": cleaned_reason,
        "patient_status": patient_status,
        "outstanding_investigations": outstanding_investigations,
        "active_treatments": active_treatments,
        "handover_id": linked_handover_id,
        "handover_summary": handover_summary,
        "responsible_personnel": responsible_personnel,
        "equipment_available_in_receiving": target_meta["equipment_available"],
        "vr_scene_key": target_meta["vr_scene_key"],
        "created_at": now,
    }


def list_session_transfers(db: sqlite3.Connection, session_id: int) -> dict[str, Any]:
    """Return the patient's current department location and complete chronological transfer trail."""
    init_department_transfer_schema(db)
    rows = db.execute(
        "SELECT * FROM patient_transfers WHERE session_id=? ORDER BY transfer_seq ASC",
        (session_id,),
    ).fetchall()
    transfers: list[dict[str, Any]] = []
    for r in rows:
        from_d = r["sending_department"]
        to_d = r["receiving_department"]
        transfers.append(
            {
                "transfer_id": r["transfer_id"],
                "session_id": r["session_id"],
                "transfer_seq": r["transfer_seq"],
                "sending_department": from_d,
                "sending_department_name": HOSPITAL_DEPARTMENTS.get(from_d, {}).get("name", from_d),
                "receiving_department": to_d,
                "receiving_department_name": HOSPITAL_DEPARTMENTS.get(to_d, {}).get("name", to_d),
                "room_id": r["room_id"],
                "bed_id": r["bed_id"],
                "transport_route": json.loads(r["transport_route_json"]),
                "reason_for_transfer": r["reason_for_transfer"],
                "patient_status": json.loads(r["patient_status_json"]),
                "outstanding_investigations": json.loads(r["outstanding_investigations_json"]),
                "active_treatments": json.loads(r["active_treatments_json"]),
                "handover_id": r["handover_id"],
                "handover_summary": json.loads(r["handover_summary_json"]),
                "responsible_personnel": json.loads(r["responsible_personnel_json"]),
                "created_at": r["created_at"],
            }
        )
    loc = get_session_location(db, session_id)
    journey_chain = ["resus"] if not transfers else [transfers[0]["sending_department"]] + [
        t["receiving_department"] for t in transfers
    ]
    return {
        "session_id": session_id,
        "current_location": loc,
        "department_journey": journey_chain,
        "transfers": transfers,
        "total_transfers": len(transfers),
    }
