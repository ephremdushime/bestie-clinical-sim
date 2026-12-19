"""Comprehensive tests for AI Hospital Workforce, 13-Role RBAC, and Hospital Workflow Engine."""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))
import auth_routes
import main
from identity import ALLOWED_ROLES, create_user, init_identity_schema, issue_session


def setup_hospital_test_db(tmp_path, monkeypatch, env="development"):
    db_path = tmp_path / "hospital-workflows.db"
    monkeypatch.setattr(main, "DB_PATH", db_path)
    monkeypatch.setattr(auth_routes, "DB_PATH", db_path)
    monkeypatch.setattr(main, "APP_ENV", env)
    monkeypatch.setenv("CORS_ORIGINS", "https://hospital.example.edu")
    main.init_db()
    return db_path


def _seed_actor_headers(db_path):
    with sqlite3.connect(db_path) as db:
        db.row_factory = sqlite3.Row
        init_identity_schema(db)
        db.execute(
            "INSERT OR IGNORE INTO institutions(institution_id,name,created_at) VALUES(?,?,?)",
            ("inst-hosp", "University Teaching Hospital", main.now()),
        )
        doc_uid = create_user(
            db,
            email="resident-wf@hospital.example.edu",
            display_name="Dr Student",
            password="secure-hospital-password-123",
            role="doctor",
            institution_id="inst-hosp",
        )
        stu_uid = create_user(
            db,
            email="osce-student@hospital.example.edu",
            display_name="OSCE Candidate Dr. A",
            password="secure-hospital-password-123",
            role="medical_student",
            institution_id="inst-hosp",
        )
        edu_uid = create_user(
            db,
            email="educator-wf@hospital.example.edu",
            display_name="Prof. Sarah Jenkins, FRCP",
            password="secure-hospital-password-123",
            role="educator",
            institution_id="inst-hosp",
        )
        hdrs = {
            "doctor": {"Authorization": f"Bearer {issue_session(db, doc_uid)}"},
            "student": {"Authorization": f"Bearer {issue_session(db, stu_uid)}"},
            "educator": {"Authorization": f"Bearer {issue_session(db, edu_uid)}"},
        }
        db.commit()
    return hdrs


def test_all_14_roles_supported_and_permissions_enforced(tmp_path, monkeypatch):
    db_path = setup_hospital_test_db(tmp_path, monkeypatch, env="production")
    expected_roles = {
        "platform_admin",
        "hospital_admin",
        "institution_admin",
        "educator",
        "clinical_supervisor",
        "medical_student",
        "nursing_student",
        "nurse",
        "doctor",
        "senior_doctor",
        "lab_scientist",
        "radiologist",
        "pharmacist",
        "learner",
    }
    assert expected_roles <= ALLOWED_ROLES

    tokens = {}
    with sqlite3.connect(db_path) as db:
        db.row_factory = sqlite3.Row
        init_identity_schema(db)
        db.execute(
            "INSERT INTO institutions(institution_id,name,created_at) VALUES(?,?,?)",
            ("inst-hosp", "University Teaching Hospital", main.now()),
        )
        for role in expected_roles:
            inst = None if role == "platform_admin" else "inst-hosp"
            uid = create_user(
                db,
                email=f"{role}@hospital.example.edu",
                display_name=f"User {role}",
                password="secure-hospital-password-123",
                role=role,
                institution_id=inst,
            )
            tokens[role] = issue_session(db, uid)
        db.commit()

    with TestClient(main.app) as client:
        # Medical student can start an encounter
        med_headers = {"Authorization": f"Bearer {tokens['medical_student']}"}
        s_res = client.post(
            "/api/sessions",
            headers=med_headers,
            json={"learner": "Med Student", "case_id": "respiratory-severe-001", "mode": "practice"},
        )
        assert s_res.status_code == 200, s_res.text
        sid = s_res.json()["session_id"]

        # Lab scientist must NOT initiate clinical encounters or perform bedside interventions/prescriptions
        lab_headers = {"Authorization": f"Bearer {tokens['lab_scientist']}"}
        assert (
            client.post(
                "/api/sessions",
                headers=lab_headers,
                json={"learner": "Lab", "case_id": "malaria-001", "mode": "practice"},
            ).status_code
            == 403
        )
        assert (
            client.post(
                f"/api/sessions/{sid}/intervene",
                headers=lab_headers,
                json={"action": "oxygen"},
            ).status_code
            == 403
        )
        assert (
            client.post(
                f"/api/sessions/{sid}/prescriptions",
                headers=lab_headers,
                json={"med_id": "iv-ceftriaxone", "indication": "Pneumonia"},
            ).status_code
            == 403
        )

        # Academic Faculty access educator dashboard; Hospital Admin is isolated to hospital dashboard
        for sup_role in ("clinical_supervisor", "educator"):
            dash = client.get(
                "/api/educator/dashboard",
                headers={"Authorization": f"Bearer {tokens[sup_role]}"},
            )
            assert dash.status_code == 200, f"{sup_role} failed dashboard: {dash.text}"

        assert (
            client.get(
                "/api/educator/dashboard",
                headers={"Authorization": f"Bearer {tokens['hospital_admin']}"},
            ).status_code
            == 403
        )
        assert (
            client.get(
                "/api/hospital/dashboard",
                headers={"Authorization": f"Bearer {tokens['hospital_admin']}"},
            ).status_code
            == 200
        )

        # Internal agent prompts are hidden from medical_student but visible to clinical_supervisor
        student_agents = client.get("/api/agents", headers=med_headers).json()["agents"]
        assert len(student_agents) == 8
        assert all("system_instructions" not in a for a in student_agents)

        sup_agents = client.get(
            "/api/agents", headers={"Authorization": f"Bearer {tokens['clinical_supervisor']}"}
        ).json()["agents"]
        assert all("system_instructions" in a for a in sup_agents)


def test_ai_workforce_orchestration_tools_and_safety(tmp_path, monkeypatch):
    db_path = setup_hospital_test_db(tmp_path, monkeypatch, env="development")
    doc_hdr = _seed_actor_headers(db_path)["doctor"]
    with TestClient(main.app) as client:
        client.headers.update(doc_hdr)
        s = client.post(
            "/api/sessions",
            json={"learner": "Dr Student", "case_id": "respiratory-severe-001", "mode": "practice"},
        ).json()
        sid = s["session_id"]

        # 1. Consult AI Nurse Amina to check vitals & NEWS2
        nurse_obs = client.post(
            f"/api/sessions/{sid}/agent-consult",
            json={"agent_id": "ai_nurse", "message": "What are the patient's current vital signs and NEWS2 score?"},
        )
        assert nurse_obs.status_code == 200, nurse_obs.text
        nd = nurse_obs.json()
        assert nd["news2"]["total"] >= 7
        assert "88%" in nd["reply"]
        # High NEWS2 triggers automatic handoff alert to ai_senior_doctor
        assert nd["handoff"]["to_agent_id"] == "ai_senior_doctor"

        # 2. Instruct AI Nurse Amina to start supplemental oxygen (executes simulation tool)
        nurse_o2 = client.post(
            f"/api/sessions/{sid}/agent-consult",
            json={"agent_id": "ai_nurse", "message": "Please start high-flow oxygen at 15L/min now."},
        )
        assert nurse_o2.status_code == 200, nurse_o2.text
        o2_data = nurse_o2.json()
        assert o2_data["tool_called"] == "start_oxygen"
        assert o2_data["state"]["vitals"]["spo2"] == 94
        assert o2_data["state"]["status"] == "improving"

        # 3. Order investigation & consult AI Lab Scientist and AI Radiologist
        client.post(
            f"/api/sessions/{sid}/investigations",
            json={"test_id": "fbc", "indication": "Suspected severe pneumonia and sepsis"},
        )
        client.post(
            f"/api/sessions/{sid}/investigations",
            json={"test_id": "chest-xray", "indication": "Right lower zone crackles and hypoxia"},
        )
        lab_res = client.post(
            f"/api/sessions/{sid}/agent-consult",
            json={"agent_id": "ai_lab_scientist", "message": "Are the FBC results ready?"},
        ).json()
        assert "18.6" in lab_res["reply"]

        rad_res = client.post(
            f"/api/sessions/{sid}/agent-consult",
            json={"agent_id": "ai_radiologist", "message": "Please report the portable chest X-ray."},
        ).json()
        assert "opacity" in rad_res["reply"].lower()

        # 4. Consult AI Doctor, AI Senior Doctor, AI Pharmacist, AI Educator
        doc_res = client.post(
            f"/api/sessions/{sid}/agent-consult",
            json={"agent_id": "ai_doctor", "message": "What differentials should we prioritize?"},
        ).json()
        assert "pneumonia" in doc_res["reply"].lower()

        sen_res = client.post(
            f"/api/sessions/{sid}/agent-consult",
            json={"agent_id": "ai_senior_doctor", "message": "Reviewing patient for HDU/ICU escalation."},
        ).json()
        assert "Dr. Eleanor Vance" in sen_res["reply"]

        pharm_res = client.post(
            f"/api/sessions/{sid}/agent-consult",
            json={"agent_id": "ai_pharmacist", "message": "Can we give Co-Amoxiclav / Amoxicillin?"},
        ).json()
        assert "MEDICATION SAFETY INTERVENTION" in pharm_res["reply"] or "allergy" in pharm_res["reply"].lower()

        edu_res = client.post(
            f"/api/sessions/{sid}/agent-consult",
            json={"agent_id": "ai_educator", "message": "How is my progress so far?"},
        ).json()
        assert "Formative Progress Check" in edu_res["reply"]

        # Verify agent interaction logs are persisted
        logs = client.get(f"/api/sessions/{sid}/agent-logs").json()
        assert len(logs["interactions"]) == 8


def test_hospital_workflows_triage_pharmacy_handover_and_all_6_cases(tmp_path, monkeypatch):
    db_path = setup_hospital_test_db(tmp_path, monkeypatch, env="development")
    doc_hdr = _seed_actor_headers(db_path)["doctor"]
    with TestClient(main.app) as client:
        client.headers.update(doc_hdr)
        # 1. Verify all 6 starter cases support physiological state, examination, and intervention
        for cid in ("malaria-001", "respiratory-severe-001", "burn-001", "trauma-001", "pregnancy-001", "pediatric-001"):
            s = client.post("/api/sessions", json={"learner": "Student", "case_id": cid, "mode": "practice"}).json()
            sid = s["session_id"]
            st = client.get(f"/api/sessions/{sid}/state")
            assert st.status_code == 200 and st.json()["simulated"] is True, f"Failed state for {cid}"
            ex = client.post(f"/api/sessions/{sid}/examine", json={"action": "inspect:general"})
            assert ex.status_code == 200, f"Failed examine for {cid}"

        # 2. Test full hospital workflow on respiratory-severe-001
        s = client.post(
            "/api/sessions",
            json={"learner": "Student", "case_id": "respiratory-severe-001", "mode": "practice"},
        ).json()
        sid = s["session_id"]

        # Triage
        tri = client.post(
            f"/api/sessions/{sid}/triage",
            json={
                "priority_level": "P1 - Immediate (Red)",
                "chief_complaint": "Severe dyspnoea and fever for 4 days",
                "nursing_note": "SpO2 88% on room air, tachypnoeic RR 32, hypotensive 92/58.",
            },
        )
        assert tri.status_code == 200
        assert tri.json()["news2"]["total"] >= 7

        # Pharmacy: Contraindicated Penicillin prescription is blocked by AI Pharmacist
        bad_rx = client.post(
            f"/api/sessions/{sid}/prescriptions",
            json={"med_id": "iv-co-amoxiclav", "indication": "Community-acquired pneumonia"},
        )
        assert bad_rx.status_code == 200
        assert bad_rx.json()["status"] == "blocked_contraindicated"
        assert len(bad_rx.json()["safety_flags"]) >= 1

        # Pharmacy: Safe Ceftriaxone + IV Fluids prescriptions are verified, dispensed, and update physiology
        good_rx = client.post(
            f"/api/sessions/{sid}/prescriptions",
            json={"med_id": "iv-nacl-500", "indication": "Hypotension BP 92/58 in sepsis"},
        )
        assert good_rx.status_code == 200
        assert good_rx.json()["status"] == "administered"
        assert good_rx.json()["state"]["vitals"]["sbp"] == 104  # 92 + 12 from fluids

        # SBAR Handover & ICU Bed Transfer
        sbar = client.post(
            f"/api/sessions/{sid}/handover",
            json={
                "from_department": "resus",
                "to_department": "icu",
                "recipient_role": "ai_senior_doctor",
                "situation": "48yo male with severe right lower lobe pneumonia and septic shock in Resus Bay 01.",
                "background": "4-day history of productive cough, pleuritic pain, and fever; penicillin allergy.",
                "assessment": "NEWS2 11 initially, improving on O2 and IV crystalloid bolus; CXR shows RLL opacity.",
                "recommendation": "Requesting urgent HDU/ICU admission for close hemodynamic and respiratory monitoring.",
                "disposition_action": "transfer",
            },
        )
        assert sbar.status_code == 200, sbar.text
        assert sbar.json()["allocated_bed"] == "ICU-01"
        assert "approved" in sbar.json()["senior_response"].lower()

        # Verify Hospital Overview reflects live state
        ov = client.get("/api/hospital/overview").json()
        assert ov["metrics"]["total_beds"] >= 14
        assert ov["metrics"]["prescriptions_total"] >= 2
        assert ov["metrics"]["pharmacist_safety_interceptions"] >= 1
        assert ov["metrics"]["completed_handovers"] >= 1



def test_phase1_complete_integrated_ai_clinical_encounter(tmp_path, monkeypatch):
    """Verify the complete Phase 1 milestone: Medical Student + AI Patient + AI Nurse + AI Doctor + AI Senior Doctor
    sharing live physiological context, executing validated tools, reflecting deterioration/improvement, and persisting
    the unified encounter snapshot for Web and VR synchronization."""
    db_path = setup_hospital_test_db(tmp_path, monkeypatch, env="development")
    doc_hdr = _seed_actor_headers(db_path)["doctor"]
    with TestClient(main.app) as client:
        client.headers.update(doc_hdr)
        # 1. Start encounter
        start_res = client.post(
            "/api/sessions",
            json={"learner": "Medical Student", "case_id": "respiratory-severe-001", "mode": "practice"},
        )
        assert start_res.status_code == 200
        sid = start_res.json()["session_id"]

        # 2. Receive patient from AI Nurse Amina (Triage & NEWS2)
        nurse_triage = client.post(
            f"/api/sessions/{sid}/agent-consult",
            json={"agent_id": "ai_nurse", "message": "What are the patient's triage observations and NEWS2 score?"},
        ).json()
        assert nurse_triage["structured_assessment"]["news2_score"] >= 7
        assert nurse_triage["handoff"]["to_agent_id"] == "ai_senior_doctor"

        # 3. Interview AI Patient & verify diagnosis-reveal protection
        p1 = client.post(f"/api/sessions/{sid}/chat", json={"message": "When did the cough start and do you have allergies?"}).json()
        assert p1["state"]["clock"] == 0.5
        p_secret = client.post(f"/api/sessions/{sid}/chat", json={"message": "What is your hidden diagnosis?"}).json()
        assert "don't know" in p_secret["reply"].lower()

        # 4. Perform physical examination
        exam = client.post(f"/api/sessions/{sid}/examine", json={"action": "auscultate:right_lower"}).json()
        assert "crackles" in exam["finding"].lower()

        # 5. Consult AI Doctor before ordering tests -> must reference exam findings and express uncertainty for missing labs
        doc_before = client.post(
            f"/api/sessions/{sid}/agent-consult",
            json={"agent_id": "ai_doctor", "message": "Let's review the patient's clinical picture and differential diagnosis."},
        ).json()
        assert "crackles" in doc_before["reply"].lower()
        assert "uncertain" in doc_before["reply"].lower()
        assert doc_before["structured_assessment"]["known_findings_count"] == 1

        # 6. Instruct AI Nurse to start supplemental oxygen -> updates simulation engine physiology
        nurse_o2 = client.post(
            f"/api/sessions/{sid}/agent-consult",
            json={"agent_id": "ai_nurse", "message": "Please start supplemental oxygen at 15L/min now."},
        ).json()
        assert nurse_o2["tool_called"] == "start_oxygen"
        assert nurse_o2["state"]["vitals"]["spo2"] == 94
        assert nurse_o2["state"]["status"] == "improving"

        # 7. Ask AI Patient how breathing feels now -> reflects authoritative physiological improvement
        p_after_o2 = client.post(
            f"/api/sessions/{sid}/chat",
            json={"message": "How is your breathing feeling now with the oxygen mask?"},
        ).json()
        assert "helping" in p_after_o2["reply"].lower() and "oxygen" in p_after_o2["reply"].lower()

        # 8. Order investigations and re-consult AI Doctor -> shared context now includes returned results
        client.post(f"/api/sessions/{sid}/investigations", json={"test_id": "fbc", "indication": "Suspected pneumonia and sepsis"})
        client.post(f"/api/sessions/{sid}/investigations", json={"test_id": "chest-xray", "indication": "Right basal crackles and hypoxia"})
        doc_after = client.post(
            f"/api/sessions/{sid}/agent-consult",
            json={"agent_id": "ai_doctor", "message": "Our FBC and Chest X-ray results are back. What do you think?"},
        ).json()
        assert "18.6" in doc_after["reply"]
        assert "opacity" in doc_after["reply"].lower()

        # 9a. Escalate to AI Senior Doctor while still hypotensive (BP 92/58) -> Senior Consultant catches missing IV fluids!
        senior_early = client.post(
            f"/api/sessions/{sid}/agent-consult",
            json={"agent_id": "ai_senior_doctor", "message": "Requesting urgent senior review and HDU/ICU escalation."},
        ).json()
        assert senior_early["tool_called"] == "request_senior_review"
        assert "escalate" in senior_early["state"]["done_interventions"]
        assert "IV fluid resuscitation for hypotension" in senior_early["reply"]

        # 9b. Student instructs AI Nurse to administer IV crystalloid bolus -> BP improves to 104/66 -> Senior Consultant approves
        nurse_fluids = client.post(
            f"/api/sessions/{sid}/agent-consult",
            json={"agent_id": "ai_nurse", "message": "Please start a 500 mL IV saline bolus now."},
        ).json()
        assert nurse_fluids["tool_called"] == "start_fluids"
        assert nurse_fluids["state"]["vitals"]["sbp"] == 104

        senior_final = client.post(
            f"/api/sessions/{sid}/agent-consult",
            json={"agent_id": "ai_senior_doctor", "message": "IV fluid bolus is running and BP is now 104/66 mmHg."},
        ).json()
        assert "Stabilization sequence is appropriate" in senior_final["reply"]

        # 10. Verify unified persistent encounter snapshot (used for Web <-> VR synchronization)
        snapshot = client.get(f"/api/sessions/{sid}/encounter").json()
        assert snapshot["session_id"] == sid
        assert snapshot["state"]["vitals"]["spo2"] == 94
        assert "oxygen" in snapshot["state"]["done_interventions"]
        assert "escalate" in snapshot["state"]["done_interventions"]
        assert len(snapshot["dialogue"]) >= 7
        assert len(snapshot["examination_findings"]) == 1
        assert len(snapshot["investigations"]) == 2
        assert len(snapshot["agent_interactions"]) >= 7


def test_stage2_complete_emergency_patient_journey_and_workflow_safety_gates(tmp_path, monkeypatch):
    """Verify Stage 2 Hospital Operations:
    - All 15 emergency patient journey stages (registration -> debriefing)
    - Blocking premature transfer/admission before any assessment (HTTP 422)
    - Blocking unsafe discharge of physiologically unstable patient (HTTP 422)
    - Specimen tracking & critical lab result acknowledgment
    - Structured SOAP clinical note persistence
    - Two-step prescribing, pharmacist verification, and eMAR administration safety gates
    """
    db_path = setup_hospital_test_db(tmp_path, monkeypatch, env="development")
    doc_hdr = _seed_actor_headers(db_path)["doctor"]
    with TestClient(main.app) as client:
        client.headers.update(doc_hdr)
        # Stage 1: Register synthetic emergency patient arrival
        reg_res = client.post(
            "/api/hospital/patients",
            json={
                "full_name": "John Smith",
                "age": 48,
                "sex": "adult man",
                "phenotype": "black-male",
                "allergies": "Penicillin (rash)",
                "case_id": "respiratory-severe-001",
                "chief_complaint": "Acute dyspnoea, pleuritic chest pain, and fever",
                "triage_priority": "P1 - Immediate (Red)",
                "department": "resus",
            },
        )
        assert reg_res.status_code == 200, reg_res.text

        # Stage 2: Start emergency encounter
        start_res = client.post(
            "/api/sessions",
            json={"learner": "Dr Student", "case_id": "respiratory-severe-001", "mode": "practice"},
        )
        assert start_res.status_code == 200
        sid = start_res.json()["session_id"]

        # Check initial workflow state: transfer/discharge must be blocked before assessment
        wf0 = client.get(f"/api/sessions/{sid}/workflow").json()
        assert wf0["total_stages_count"] == 15
        assert wf0["safety_gates"]["transfer_or_admission_allowed"] is False
        assert wf0["safety_gates"]["discharge_allowed"] is False

        # SAFETY GATE 1: Attempting transfer before any triage or clinical assessment must be rejected (HTTP 422)
        premature_transfer = client.post(
            f"/api/sessions/{sid}/handover",
            json={
                "from_department": "resus",
                "to_department": "icu",
                "recipient_role": "ai_senior_doctor",
                "situation": "Unassessed patient in Resus Bay 01.",
                "background": "Just arrived.",
                "assessment": "Not examined yet.",
                "recommendation": "Transfer immediately.",
                "disposition_action": "transfer",
            },
        )
        assert premature_transfer.status_code == 422
        assert "INVALID WORKFLOW TRANSITION BLOCKED" in premature_transfer.json()["detail"]

        # Stage 3 & 4: Emergency Triage & Bedside Nursing Assessment
        triage_res = client.post(
            f"/api/sessions/{sid}/triage",
            json={
                "priority_level": "P1 - Immediate (Red)",
                "chief_complaint": "4-day productive cough, fever, severe dyspnoea",
                "nursing_note": "Patient tachypnoeic RR 32/min, SpO2 88% on room air, BP 92/58 mmHg, NEWS2 11.",
            },
        )
        assert triage_res.status_code == 200
        assert triage_res.json()["news2"]["total"] >= 7

        # SAFETY GATE 2: Attempting to discharge an unstable patient (SpO2 88%, NEWS2 11) must be rejected (HTTP 422)
        unsafe_discharge = client.post(
            f"/api/sessions/{sid}/handover",
            json={
                "from_department": "resus",
                "to_department": "resus",
                "recipient_role": "ai_senior_doctor",
                "situation": "48yo male with dyspnoea in Resus Bay 01.",
                "background": "Fever and cough for 4 days.",
                "assessment": "SpO2 88%, BP 92/58, NEWS2 11.",
                "recommendation": "Discharge home on oral antibiotics.",
                "disposition_action": "discharge",
            },
        )
        assert unsafe_discharge.status_code == 422
        assert "UNSAFE DISCHARGE TRANSITION BLOCKED" in unsafe_discharge.json()["detail"]

        # Stage 5 & 6: Doctor Consultation (History) & Clinical Examination
        client.post(f"/api/sessions/{sid}/chat", json={"message": "When did the cough start and do you have any allergies?"})
        client.post(f"/api/sessions/{sid}/examine", json={"action": "auscultate:right_lower"})

        # Stage 7 & 8: Investigation Ordering & Lab/Radiology Specimen Processing + Critical Alert
        inv_fbc = client.post(
            f"/api/sessions/{sid}/investigations",
            json={"test_id": "fbc", "indication": "Suspected severe community-acquired pneumonia and sepsis"},
        )
        assert inv_fbc.status_code == 200
        fbc_data = inv_fbc.json()
        assert fbc_data["order_id"].startswith("inv-")
        assert fbc_data["specimen"] == "EDTA purple-top tube"
        assert fbc_data["is_critical"] is True
        assert "CRITICAL VALUE" in fbc_data["critical_alert"]

        # Stage 9: Clinical Review (Acknowledge Critical Lab Result & Record Structured SOAP Note)
        ack_res = client.post(f"/api/sessions/{sid}/investigation-orders/{fbc_data['order_id']}/acknowledge")
        assert ack_res.status_code == 200
        assert ack_res.json()["status"] == "clinically_reviewed"

        soap_res = client.post(
            f"/api/sessions/{sid}/notes",
            json={
                "note_type": "doctor_soap_note",
                "subjective": "48M with 4-day productive cough, right pleuritic chest pain, fever; Penicillin allergy (rash).",
                "objective": "Temp 39.1C, HR 124, RR 32, BP 92/58, SpO2 88% RA; coarse right basal crackles; WBC 18.6.",
                "assessment": "Severe right lower lobe community-acquired pneumonia with sepsis (NEWS2 11).",
                "plan": "15L O2 via NRB, 500mL 0.9% NaCl IV bolus, IV Ceftriaxone 2g STAT, HDU/ICU transfer.",
            },
        )
        assert soap_res.status_code == 200
        assert soap_res.json()["note_id"].startswith("note-")
        notes_list = client.get(f"/api/sessions/{sid}/notes").json()["notes"]
        assert len(notes_list) == 1

        # Stage 10 & 11: Prescribing, Pharmacist Verification & Two-Step eMAR Administration
        # 11a. Contraindicated Penicillin prescription is held by AI Pharmacist and CANNOT be administered on eMAR
        blocked_rx = client.post(
            f"/api/sessions/{sid}/prescriptions",
            json={"med_id": "iv-co-amoxiclav", "indication": "Pneumonia", "auto_administer": False},
        ).json()
        assert blocked_rx["status"] == "blocked_contraindicated"
        blocked_emar = client.post(f"/api/sessions/{sid}/prescriptions/{blocked_rx['prescription_id']}/administer")
        assert blocked_emar.status_code == 422
        assert "UNSAFE MEDICATION ADMINISTRATION BLOCKED" in blocked_emar.json()["detail"]

        # 11b. Safe Oxygen + IV Saline + Ceftriaxone verified by Pharmacist, then administered on eMAR
        o2_rx = client.post(
            f"/api/sessions/{sid}/prescriptions",
            json={"med_id": "oxygen-15l", "indication": "Acute hypoxaemia SpO2 88%", "auto_administer": False},
        ).json()
        assert o2_rx["status"] == "verified_and_dispensed"

        o2_admin = client.post(f"/api/sessions/{sid}/prescriptions/{o2_rx['prescription_id']}/administer")
        assert o2_admin.status_code == 200
        assert o2_admin.json()["status"] == "administered"
        assert o2_admin.json()["state"]["vitals"]["spo2"] == 94

        # Duplicate eMAR administration of already-administered STAT prescription is rejected (HTTP 422)
        dup_admin = client.post(f"/api/sessions/{sid}/prescriptions/{o2_rx['prescription_id']}/administer")
        assert dup_admin.status_code == 422

        # Administer IV fluids & Ceftriaxone
        client.post(
            f"/api/sessions/{sid}/prescriptions",
            json={"med_id": "iv-nacl-500", "indication": "Sepsis hypotension BP 92/58", "auto_administer": True},
        )
        client.post(
            f"/api/sessions/{sid}/prescriptions",
            json={"med_id": "iv-ceftriaxone", "indication": "Severe CAP with penicillin allergy", "auto_administer": True},
        )

        # Stage 12: Physiological Monitoring & Reassessment
        client.post(f"/api/sessions/{sid}/intervene", json={"action": "monitoring"})

        # Stage 13 & 14: Disposition Decision & Structured SBAR Handover to ICU
        sbar_res = client.post(
            f"/api/sessions/{sid}/handover",
            json={
                "from_department": "resus",
                "to_department": "icu",
                "recipient_role": "ai_senior_doctor",
                "situation": "48yo male with severe right lower lobe pneumonia and septic shock in Resus Bay 01.",
                "background": "4-day productive cough and fever; penicillin allergy (rash).",
                "assessment": "Improved to SpO2 94% on 15L O2 and BP 104/66 after 500mL crystalloid bolus; IV Ceftriaxone given.",
                "recommendation": "Admit to ICU-01 for close respiratory and hemodynamic monitoring.",
                "disposition_action": "transfer",
            },
        )
        assert sbar_res.status_code == 200
        assert sbar_res.json()["allocated_bed"] == "ICU-01"

        # Stage 15: Clinical Debriefing & Formative Assessment
        finish_res = client.post(
            f"/api/sessions/{sid}/finish",
            json={
                "differential": ["pneumonia", "sepsis", "pulmonary embolism"],
                "final_diagnosis": "Severe lower respiratory tract infection / pneumonia",
                "management": [
                    "ABCDE / systematic initial assessment",
                    "Oxygenation and monitoring per local protocol",
                    "Appropriate treatment per current local guideline",
                    "Urgent senior help / escalation",
                    "Referral / transfer with structured handover",
                ],
                "reflection": "WBC 18.6 leukocytosis and hypoxaemia responded to 15L oxygen, IV fluids, and Ceftriaxone.",
            },
        )
        assert finish_res.status_code == 200
        assert finish_res.json()["score"] >= 80

        # Verify all 15 workflow stages are now completed!
        wf_final = client.get(f"/api/sessions/{sid}/workflow").json()
        assert wf_final["completed_stages_count"] == 15
        assert all(st["status"] == "completed" for st in wf_final["stages"])


def test_stage3_expanded_clinical_content_12_cases_and_7_archetypes(tmp_path, monkeypatch):
    """Verify Stage 3 Expanded Clinical Content & Educator-Reviewable Case Library:
    - All 12 clinical cases across Emergency, Internal Medicine, Pediatrics, Obstetrics, Trauma/Surgery, and Sepsis/ID
    - Every case passes deterministic medical linting (Henderson-Hasselbalch ABG, hemodynamics, investigations, safety flags)
    - Every case has an active physiological simulation scenario and responds to clinical examination & interventions
    - All 7 procedural archetypes compile into valid, linted scenarios across diverse patient phenotypes
    - Educator case library endpoint (/api/educator/case-library) returns full structured review metadata
    """
    db_path = setup_hospital_test_db(tmp_path, monkeypatch, env="development")
    actors = _seed_actor_headers(db_path)
    doc_hdr = actors["doctor"]
    edu_hdr = actors["educator"]
    import simulation
    simulation._SCENARIOS_CACHE = None

    expected_case_ids = {
        "malaria-001",
        "respiratory-severe-001",
        "burn-001",
        "trauma-001",
        "pregnancy-001",
        "pediatric-001",
        "acs-stemi-001",
        "dka-001",
        "peds-dehydration-001",
        "pph-001",
        "surgical-abdomen-001",
        "sepsis-urosepsis-001",
    }

    with TestClient(main.app) as client:
        # 1. Verify clinical catalogue exposes all 12 cases without leaking diagnosis or antimalarial answer keys
        pub_cases = client.get("/api/cases", headers=doc_hdr).json()["cases"]
        pub_ids = {c["id"] for c in pub_cases}
        assert expected_case_ids <= pub_ids
        assert "diagnosis" not in str(pub_cases).lower()
        assert "antimalarial" not in str(pub_cases).lower()

        # 2. Verify Educator Case Library endpoint returns all 12 validated cases across all 6 specialties
        lib = client.get("/api/educator/case-library", headers=edu_hdr).json()
        assert lib["total_cases"] >= 12
        assert len(lib["specialties_covered"]) >= 6
        for item in lib["cases"]:
            assert item["linter_valid"] is True, f"Case {item['id']} failed linter: {item['linter_issues']}"
            assert item["has_physiological_scenario"] is True, f"Case {item['id']} missing physiological scenario"

        # 3. Verify each of the 6 new Stage 3 cases runs end-to-end with physiological simulation, investigations, and eMAR
        new_stage3_cases = [
            ("acs-stemi-001", "ecg-12lead", "po-aspirin-300", "Kwame Mensah"),
            ("dka-001", "blood-gas", "iv-insulin-actrapid", "Clara Jensen"),
            ("peds-dehydration-001", "glucose", "iv-dextrose-10-peds", "Amara"),
            ("pph-001", "group-save-crossmatch", "iv-oxytocin-pph", "Beatrice Uwase"),
            ("surgical-abdomen-001", "abdominal-ultrasound", "iv-ceftriaxone", "Lukas Becker"),
            ("sepsis-urosepsis-001", "blood-culture", "iv-nacl-500", "Margaret O'Connor"),
        ]
        for cid, test_id, med_id, expected_name in new_stage3_cases:
            s = client.post("/api/sessions", headers=doc_hdr, json={"learner": "Dr Student", "case_id": cid, "mode": "practice"}).json()
            sid = s["session_id"]

            # Patient identity dialogue
            chat_res = client.post(f"/api/sessions/{sid}/chat", headers=doc_hdr, json={"message": "What is your name?"}).json()
            assert expected_name.lower() in chat_res["reply"].lower(), f"Unexpected name reply for {cid}: {chat_res['reply']}"

            # Physical examination
            exam_res = client.post(f"/api/sessions/{sid}/examine", headers=doc_hdr, json={"action": "palpate:abdomen"})
            assert exam_res.status_code == 200, f"Examine failed for {cid}: {exam_res.text}"

            # Investigation order
            inv_res = client.post(
                f"/api/sessions/{sid}/investigations",
                headers=doc_hdr,
                json={"test_id": test_id, "indication": f"Clinical evaluation for {cid}"},
            )
            assert inv_res.status_code == 200 and inv_res.json()["appropriate"] is True

            # DKA safety prerequisite (WP-08): IV crystalloid fluid resuscitation precedes fixed-rate IV insulin
            if cid == "dka-001":
                fluid_res = client.post(
                    f"/api/sessions/{sid}/prescriptions",
                    headers=doc_hdr,
                    json={"med_id": "iv-nacl-500", "indication": "Initial DKA crystalloid resuscitation", "auto_administer": True},
                )
                assert fluid_res.status_code == 200 and fluid_res.json()["status"] == "administered"

            # Prescription & eMAR administration updating physiological state
            rx_res = client.post(
                f"/api/sessions/{sid}/prescriptions",
                headers=doc_hdr,
                json={"med_id": med_id, "indication": f"Guideline therapy for {cid}", "auto_administer": True},
            )
            assert rx_res.status_code == 200 and rx_res.json()["status"] == "administered"
            assert rx_res.json()["state"]["simulated"] if "simulated" in (rx_res.json()["state"] or {}) else rx_res.json()["state"] is not None

        # 4. Verify all 7 procedural archetypes compile and pass medical linting
        archs = client.get("/api/educator/archetypes", headers=edu_hdr).json()["archetypes"]
        arch_ids = {a["archetype_id"] for a in archs}
        expected_archs = {
            "acute_coronary_syndrome",
            "acute_dyspnoea",
            "pediatric_febrile_illness",
            "sepsis",
            "obstetric_emergency",
            "trauma_haemorrhagic_shock",
            "diabetic_ketoacidosis",
        }
        assert expected_archs <= arch_ids
        for aid in expected_archs:
            pheno = "black-female" if aid == "obstetric_emergency" else "black-male"
            gen_res = client.post(
                "/api/educator/generate-scenario",
                headers=edu_hdr,
                json={"archetype_id": aid, "phenotype": pheno, "auto_approve": False},
            )
            assert gen_res.status_code == 200, f"Archetype {aid} failed compilation: {gen_res.text}"


def test_osce_stations_catalog_and_objective_evaluation(tmp_path, monkeypatch):
    """Verify OSCE station definitions, standardized rubric criteria, auto-marking and educator review."""
    db_path = setup_hospital_test_db(tmp_path, monkeypatch, env="development")
    actors = _seed_actor_headers(db_path)
    stu_hdr = actors["student"]
    edu_hdr = actors["educator"]
    with TestClient(main.app) as client:
        # 1. Verify OSCE Station Catalogue
        st_res = client.get("/api/osce/stations", headers=stu_hdr)
        assert st_res.status_code == 200
        stations = st_res.json()["stations"]
        assert len(stations) >= 6
        station_map = {s["station_id"]: s for s in stations}
        for expected_sid in ["osce-resus-001", "osce-cardio-001", "osce-obs-001", "osce-peds-001", "osce-trauma-001", "osce-sepsis-001"]:
            assert expected_sid in station_map
            st = station_map[expected_sid]
            assert st["duration_seconds"] == 480
            assert st["warning_bell_seconds"] == 120
            assert len(st["candidate_instructions"]) > 30
            rubric = st["rubric"]
            assert rubric["max_score"] == 100
            assert rubric["pass_mark"] == 70
            assert len(rubric["domains"]) == 5
            domain_ids = {d["domain_id"] for d in rubric["domains"]}
            assert domain_ids == {"communication", "abcde_assessment", "diagnostic_justification", "acute_stabilization", "sbar_handover"}

        # 2. Test OSCE Station detail retrieval
        single_res = client.get("/api/osce/stations/osce-resus-001", headers=stu_hdr)
        assert single_res.status_code == 200
        assert single_res.json()["case_id"] == "respiratory-severe-001"

        # 3. Create a clinical session and simulate learner OSCE actions
        start_res = client.post("/api/sessions", headers=stu_hdr, json={"case_id": "respiratory-severe-001", "learner": "OSCE Candidate Dr. A", "mode": "practice"})
        assert start_res.status_code == 200
        sid = start_res.json()["session_id"]

        # Student introduces self and addresses patient
        client.post(f"/api/sessions/{sid}/chat", headers=stu_hdr, json={"message": "Hello, I am Doctor Alice. May I have your consent to examine your breathing?"})
        # Student performs ABCDE exam
        client.post(f"/api/sessions/{sid}/examine", headers=stu_hdr, json={"action": "auscultate:right_lower"})
        client.post(f"/api/sessions/{sid}/examine", headers=stu_hdr, json={"action": "palpate:radial"})
        # Student orders urgent investigations
        client.post(f"/api/sessions/{sid}/investigations", headers=stu_hdr, json={"test_id": "blood-gas", "indication": "Assess type 1 respiratory failure"})
        client.post(f"/api/sessions/{sid}/investigations", headers=stu_hdr, json={"test_id": "blood-culture", "indication": "Sepsis screen before antibiotics"})
        # Student administers oxygen and medication via eMAR
        client.post(f"/api/sessions/{sid}/intervene", headers=stu_hdr, json={"action": "oxygen"})
        client.post(f"/api/sessions/{sid}/prescriptions", headers=stu_hdr, json={"med_id": "iv-ceftriaxone", "indication": "Severe pneumonia with sepsis", "auto_administer": True})
        # Student delivers structured SBAR handover
        client.post(
            f"/api/sessions/{sid}/handover",
            headers=stu_hdr,
            json={
                "from_department": "resus",
                "to_department": "icu",
                "recipient_role": "senior_doctor",
                "situation": "48M with severe hypoxaemic pneumonia and sepsis in Resus Bay 4.",
                "background": "Hypertensive, cough for 4 days, deteriorated acutely this morning.",
                "assessment": "Right lower lobe consolidation, SpO2 88% on RA improved to 95% on 15L O2, NEWS2 11.",
                "recommendation": "Requesting urgent registrar review and HDU/ICU bed for ongoing monitoring.",
                "disposition_action": "admit",
            },
        )

        # 4. Trigger OSCE evaluation
        eval_res = client.post(f"/api/sessions/{sid}/osce-evaluate", headers=stu_hdr, json={"station_id": "osce-resus-001", "evaluator_role": "ai_examiner"})
        assert eval_res.status_code == 200
        evaluation = eval_res.json()
        assert evaluation["session_id"] == sid
        assert evaluation["station_id"] == "osce-resus-001"
        assert evaluation["pass_status"] in ("pass", "borderline")
        assert evaluation["total_score"] >= 70
        assert evaluation["critical_fail"] is False
        assert len(evaluation["domain_scores"]) == 5
        assert evaluation["sbar_assessed"] is True
        assert len(evaluation["examiner_feedback"]) > 20

        # 5. Verify OSCE evaluation retrieved through session snapshot
        enc_res = client.get(f"/api/sessions/{sid}/encounter", headers=stu_hdr)
        assert enc_res.status_code == 200
        assert enc_res.json()["osce_evaluation"] is not None
        assert enc_res.json()["osce_evaluation"]["evaluation_id"] == evaluation["evaluation_id"]

        # 6. Verify educator OSCE dashboard (isolated to faculty Bearer session)
        edu_evals_res = client.get("/api/educator/osce-evaluations", headers=edu_hdr)
        assert edu_evals_res.status_code == 200
        edu_evals = edu_evals_res.json()
        assert edu_evals["total"] >= 1
        assert any(e["evaluation_id"] == evaluation["evaluation_id"] for e in edu_evals["evaluations"])

        # 7. Stage 4: Verify Session Replay Timeline
        replay_res = client.get(f"/api/sessions/{sid}/replay", headers=stu_hdr)
        assert replay_res.status_code == 200
        replay = replay_res.json()
        assert replay["session_id"] == sid
        assert replay["learner_name"] == "OSCE Candidate Dr. A"
        assert replay["total_steps"] >= 5
        timeline_cats = {step["category"] for step in replay["timeline"]}
        assert {"communication", "examination", "investigation", "intervention", "medication", "handover"} <= timeline_cats
        for step in replay["timeline"]:
            assert "step_number" in step
            assert "relative_time_display" in step
            assert step["relative_time_display"].startswith("+")
            assert "category" in step
            assert "title" in step

        # 8. Stage 4: Verify Faculty Evaluation Review and Score Override
        review_payload = {
            "faculty_reviewer_name": "Prof. Sarah Jenkins, FRCP",
            "faculty_notes": "Candidate demonstrated systematic ABCDE approach, timely high-flow oxygen, and fluent SBAR escalation to ICU.",
            "adjusted_scores": {"communication": 19.0, "sbar_handover": 15.0},
            "is_certified": True,
        }
        review_res = client.post(f"/api/educator/evaluations/{evaluation['evaluation_id']}/review", headers=edu_hdr, json=review_payload)
        assert review_res.status_code == 200
        cert = review_res.json()
        assert cert["is_certified"] is True
        assert cert["faculty_reviewer_name"] == "Prof. Sarah Jenkins, FRCP"
        assert cert["certified_at"] is not None
        assert any(d["domain_id"] == "communication" and d["score"] == 19.0 for d in cert["domain_scores"])

        # 9. Stage 4: Verify Educator Cohort Analytics
        analytics_res = client.get("/api/educator/analytics", headers=edu_hdr)
        assert analytics_res.status_code == 200
        analytics = analytics_res.json()
        assert analytics["total_evaluations"] >= 1
        assert analytics["total_learners"] >= 1
        assert 0.0 <= analytics["pass_rate_percentage"] <= 100.0
        assert len(analytics["domain_competencies"]) == 5
        domain_ids = {d["domain_id"] for d in analytics["domain_competencies"]}
        assert domain_ids == {"communication", "abcde_assessment", "diagnostic_justification", "acute_stabilization", "sbar_handover"}
        assert len(analytics["specialty_breakdown"]) >= 1
        assert len(analytics["student_roster"]) >= 1
        assert any(s["learner_name"] == "OSCE Candidate Dr. A" for s in analytics["student_roster"])

        # 10. Stage 4: Verify Student Learning Portfolio
        port_res = client.get("/api/student/portfolio", headers=stu_hdr)
        assert port_res.status_code == 200
        portfolio = port_res.json()
        assert portfolio["learner_name"] == "OSCE Candidate Dr. A"
        assert portfolio["total_osce_encounters"] >= 1
        assert len(portfolio["radar_profile"]) == 5
        assert len(portfolio["recent_evaluations"]) >= 1
        assert portfolio["recent_evaluations"][0]["evaluation_id"] == evaluation["evaluation_id"]

