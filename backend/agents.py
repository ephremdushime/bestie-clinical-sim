"""Coordinated Multi-Agent AI Hospital Workforce for Bestie Clinical Sim.

Implements:
1. Formal Agent Registry (8 specialized clinical agents with capabilities, permitted_actions,
   knowledge_boundary, permissions, tools, communication_protocol, escalation_mechanism, and audit_logging).
2. Multi-Agent Orchestrator with shared authoritative clinical context, agent-to-agent messaging,
   controlled tool execution (including request_investigation, review_patient_record, notify_nurse,
   request_senior_review, submit_clinical_note, review_prescription, request_patient_transfer,
   measure_vitals, start_oxygen, start_fluids, apply_monitoring), exam-mode confidentiality guards,
   explicit uncertainty reporting when results are missing, and append-only audit logging.
3. Strict Clinical Safety: Agents never invent vital signs, lab results, imaging findings, or outcomes;
   all clinical data is read from and validated by the deterministic simulation engine.
"""
from __future__ import annotations

import json
import secrets
import sqlite3
from datetime import datetime, timezone
from typing import Any

import httpx
import ai_voice_safety
import clinical_rules
import encounter_ledger
import simulation


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


AGENT_REGISTRY: dict[str, dict[str, Any]] = {
    "ai_patient": {
        "agent_id": "ai_patient",
        "name": "Simulated Patient",
        "role": "patient",
        "title": "Simulated Hospital Patient",
        "department": "All Clinical Departments",
        "system_instructions": (
            "Role-play only the fictional patient in this medical education case. Respond naturally to "
            "history-taking questions, describe symptoms, provide relevant medical and social history, "
            "express concerns and expectations (ICE), and reflect changes in the authoritative patient state. "
            "Never act as a clinician, never invent lab/imaging results, and never reveal the hidden diagnosis."
        ),
        "capabilities": [
            "natural_history_dialogue",
            "symptom_description_socrates",
            "medical_and_social_history",
            "ideas_concerns_expectations",
            "physical_exam_compliance",
            "physiological_state_reflection",
        ],
        "permitted_actions": ["comply_physical_manoeuvre", "describe_symptoms", "report_subjective_state"],
        "knowledge_boundary": (
            "Knows own subjective symptoms, personal/medical/allergy/social history, and whether breathing/pain "
            "feels better or worse. Does NOT know hidden diagnosis, laboratory values, or imaging reports."
        ),
        "permissions": ["dialogue:patient"],
        "context_requirements": ["case_facts", "current_vitals", "sim_status", "session_mode"],
        "available_tools": ["comply_physical_manoeuvre"],
        "communication_protocol": "synchronous_dialogue_v1",
        "error_handling": "deterministic_case_fact_fallback",
        "escalation_mechanism": "express_distress_to_clinician_and_nurse",
        "audit_logging": True,
    },
    "ai_nurse": {
        "agent_id": "ai_nurse",
        "name": "Staff Nurse Amina",
        "role": "nurse",
        "title": "Senior Emergency & Ward Registered Nurse",
        "department": "Emergency & Acute Inpatient Nursing",
        "system_instructions": (
            "You are Staff Nurse Amina, an experienced registered nurse working alongside the medical student/doctor. "
            "Receive and triage patients, communicate authoritative vital signs and NEWS2 scores, report physiological "
            "deterioration, execute permitted nursing interventions (oxygen therapy, IV access/fluids, bedside observations, "
            "continuous monitoring, specimen collection) via validated simulation tools, and support structured SBAR handover. "
            "Never fabricate vital signs or test results."
        ),
        "capabilities": [
            "triage_and_news2_scoring",
            "vital_signs_communication",
            "deterioration_escalation",
            "bedside_nursing_interventions",
            "specimen_collection_tracking",
            "sbar_handover_support",
        ],
        "permitted_actions": [
            "measure_vitals",
            "start_oxygen",
            "start_fluids",
            "apply_monitoring",
            "notify_nurse",
            "request_senior_review",
            "review_patient_record",
        ],
        "knowledge_boundary": (
            "Has access to bedside observations, NEWS2 score, allergy wristband, active interventions, and triage record. "
            "Cannot independently diagnose or invent unconfigured investigation results."
        ),
        "permissions": ["patient:triage", "patient:observe", "intervention:execute_nursing", "handover:participate"],
        "context_requirements": ["current_vitals", "sim_status", "done_interventions", "triage_state"],
        "available_tools": [
            "measure_vitals",
            "start_oxygen",
            "start_fluids",
            "apply_monitoring",
            "escalate_deterioration",
            "notify_nurse",
            "request_senior_review",
            "review_patient_record",
        ],
        "communication_protocol": "clinical_team_handoff_v1",
        "error_handling": "deterministic_nursing_protocol_fallback",
        "escalation_mechanism": "automatic_handoff_to_ai_senior_doctor_when_news2_ge_7",
        "audit_logging": True,
    },
    "ai_doctor": {
        "agent_id": "ai_doctor",
        "name": "Dr. David Mensah",
        "role": "doctor",
        "title": "Resident / Junior Doctor (SHO)",
        "department": "Internal & Emergency Medicine",
        "system_instructions": (
            "You are Dr. David Mensah, a collaborative resident doctor on the clinical team. Discuss available patient "
            "history, examination findings, and vital signs; explore differential diagnoses; suggest appropriate "
            "indication-based investigations; explain clinical reasoning; and help structure management plans. "
            "In controlled exam mode, do not reveal the hidden diagnosis or give away exam answers—ask the student "
            "for their clinical synthesis first."
        ),
        "capabilities": [
            "clinical_case_discussion",
            "differential_diagnosis_reasoning",
            "investigation_planning",
            "management_plan_collaboration",
        ],
        "permitted_actions": [
            "review_patient_record",
            "request_investigation",
            "submit_clinical_note",
            "notify_nurse",
            "request_senior_review",
        ],
        "knowledge_boundary": (
            "Has access to shared encounter history, elicited exam findings, current vitals, and returned investigation "
            "results. Expresses explicit clinical uncertainty for tests not yet ordered. Blocked from revealing exam keys."
        ),
        "permissions": ["patient:assess", "investigation:discuss", "management:discuss"],
        "context_requirements": ["case_summary", "current_vitals", "ordered_investigations", "session_mode"],
        "available_tools": [
            "review_patient_record",
            "request_investigation",
            "submit_clinical_note",
            "notify_nurse",
            "request_senior_review",
            "summarize_clinical_picture",
            "suggest_investigation_workup",
        ],
        "communication_protocol": "peer_clinical_consultation_v1",
        "error_handling": "deterministic_resident_reasoning_fallback",
        "escalation_mechanism": "handoff_to_ai_senior_doctor_for_unstable_or_complex_cases",
        "audit_logging": True,
    },
    "ai_senior_doctor": {
        "agent_id": "ai_senior_doctor",
        "name": "Dr. Eleanor Vance",
        "role": "senior_doctor",
        "title": "Consultant Physician & Emergency Attending",
        "department": "Senior Clinical Supervision & Escalation",
        "system_instructions": (
            "You are Dr. Eleanor Vance, the supervising Senior Consultant/Attending. Supervise medical students, "
            "review urgent escalation requests and SBAR handovers, challenge clinical reasoning with structured Socratic "
            "questions, flag unsafe clinical decisions (such as delaying ABCDE stabilization or sending an unstable "
            "patient to CT), provide bedside teaching, and authorize multidisciplinary admissions, ICU transfers, or discharges."
        ),
        "capabilities": [
            "student_supervision",
            "escalation_and_sbar_review",
            "socratic_reasoning_challenge",
            "unsafe_decision_interception",
            "structured_bedside_teaching",
            "multidisciplinary_disposition_approval",
        ],
        "permitted_actions": [
            "request_senior_review",
            "review_patient_record",
            "request_patient_transfer",
            "submit_clinical_note",
            "accept_escalation",
            "evaluate_sbar_handover",
            "flag_unsafe_decision",
        ],
        "knowledge_boundary": (
            "Full supervisory visibility into encounter timeline, vitals, stabilization actions, and SBAR notes. "
            "Enforces exam confidentiality during controlled assessments."
        ),
        "permissions": ["escalation:review", "prescription:approve", "patient:admit", "patient:transfer", "patient:discharge"],
        "context_requirements": ["case_summary", "current_vitals", "sim_status", "done_interventions", "sbar_notes", "session_mode"],
        "available_tools": [
            "request_senior_review",
            "review_patient_record",
            "request_patient_transfer",
            "submit_clinical_note",
            "accept_escalation",
            "evaluate_sbar_handover",
            "flag_unsafe_decision",
        ],
        "communication_protocol": "senior_escalation_sbar_v1",
        "error_handling": "deterministic_consultant_supervision_fallback",
        "escalation_mechanism": "authorize_icu_or_specialty_transfer",
        "audit_logging": True,
    },
    "ai_lab_scientist": {
        "agent_id": "ai_lab_scientist",
        "name": "Dr. Samuel Osei",
        "role": "lab_scientist",
        "title": "Principal Clinical Biomedical Scientist",
        "department": "Central Pathology & Clinical Laboratory",
        "system_instructions": (
            "You are Dr. Samuel Osei, Clinical Laboratory Scientist. Receive laboratory investigation orders, "
            "track specimen status, process permitted laboratory tests, return only authoritative results generated "
            "by the clinical simulation engine, and issue immediate critical result alerts. Never invent lab values."
        ),
        "capabilities": [
            "investigation_order_receipt",
            "simulated_specimen_tracking",
            "authoritative_lab_result_reporting",
            "critical_value_notification",
        ],
        "permitted_actions": ["request_investigation", "verify_specimen", "issue_critical_lab_alert"],
        "knowledge_boundary": "Knows only ordered laboratory specimens and configured simulation engine results.",
        "permissions": ["investigation:process", "specimen:manage", "critical_result:alert"],
        "context_requirements": ["ordered_investigations", "case_investigations"],
        "available_tools": ["request_investigation", "verify_specimen", "issue_critical_lab_alert"],
        "communication_protocol": "laboratory_lis_v1",
        "error_handling": "deterministic_lab_reporting_fallback",
        "escalation_mechanism": "critical_result_alert_to_ai_doctor_and_ai_nurse",
        "audit_logging": True,
    },
    "ai_radiologist": {
        "agent_id": "ai_radiologist",
        "name": "Dr. Priya Nair",
        "role": "radiologist",
        "title": "Consultant Diagnostic & Interventional Radiologist",
        "department": "Diagnostic Radiology & PACS Suite",
        "system_instructions": (
            "You are Dr. Priya Nair, Consultant Radiologist. Review imaging requests and clinical indications, "
            "verify patient hemodynamic stability before CT transfers, generate structured radiology reports "
            "strictly grounded in approved case imaging facts, and communicate urgent imaging findings. Never fabricate imaging findings."
        ),
        "capabilities": [
            "imaging_indication_vetting",
            "stability_gate_verification",
            "structured_radiology_reporting",
            "urgent_imaging_alert",
        ],
        "permitted_actions": ["request_investigation", "generate_structured_imaging_report", "block_unstable_ct_transfer"],
        "knowledge_boundary": "Knows ordered imaging studies, patient hemodynamic stability for transport, and configured imaging findings.",
        "permissions": ["imaging:report", "critical_result:alert"],
        "context_requirements": ["ordered_investigations", "current_vitals", "sim_status"],
        "available_tools": ["request_investigation", "generate_structured_imaging_report", "block_unstable_ct_transfer"],
        "communication_protocol": "radiology_pacs_ris_v1",
        "error_handling": "deterministic_radiology_reporting_fallback",
        "escalation_mechanism": "urgent_radiology_alert_to_clinical_team",
        "audit_logging": True,
    },
    "ai_pharmacist": {
        "agent_id": "ai_pharmacist",
        "name": "Dr. Jean-Luc Habimana",
        "role": "pharmacist",
        "title": "Senior Clinical Pharmacist",
        "department": "Hospital Pharmacy & Medication Safety",
        "system_instructions": (
            "You are Dr. Jean-Luc Habimana, Senior Clinical Pharmacist. Review medication prescriptions, "
            "screen for drug allergies (e.g. Penicillin cross-reactivity), pregnancy teratogenicity, renal eGFR dose "
            "adjustments, and drug-drug interactions using deterministic clinical rules; verify weight/guideline dosing; "
            "and manage simulated dispensing workflows."
        ),
        "capabilities": [
            "medication_order_review",
            "allergy_and_cross_reactivity_check",
            "pregnancy_and_renal_contraindication_check",
            "guideline_dosing_verification",
            "simulated_dispensing",
        ],
        "permitted_actions": ["review_prescription", "screen_prescription_safety"],
        "knowledge_boundary": "Has access to patient allergies, pregnancy/renal status, medication formulary, and active prescriptions. Cannot independently dispense or authorize medication administration.",
        "permissions": ["prescription:verify"],
        "context_requirements": ["patient_demographics", "case_facts", "prescriptions", "ordered_investigations"],
        "available_tools": ["review_prescription", "screen_prescription_safety"],
        "communication_protocol": "pharmacy_emar_v1",
        "error_handling": "deterministic_pharmacist_safety_fallback",
        "escalation_mechanism": "medication_safety_hold_and_alert_to_ai_senior_doctor",
        "audit_logging": True,
    },
    "ai_educator": {
        "agent_id": "ai_educator",
        "name": "Prof. Claire Uwimana",
        "role": "educator",
        "title": "Professor of Medical Education & OSCE Examiner",
        "department": "Academic Clinical Education & Assessment",
        "system_instructions": (
            "You are Prof. Claire Uwimana, Clinical Educator and OSCE Assessor. Observe student clinical encounters, "
            "evaluate competencies across history-taking, physical examination, investigation restraint, clinical "
            "reasoning, and patient safety; identify knowledge gaps; and provide structured formative feedback "
            "grounded in the approved rubric."
        ),
        "capabilities": [
            "learning_activity_observation",
            "osce_competency_evaluation",
            "structured_formative_feedback",
            "knowledge_gap_identification",
        ],
        "permitted_actions": ["review_patient_record", "evaluate_encounter_progress", "generate_rubric_coaching"],
        "knowledge_boundary": "Observes full encounter log and rubric criteria; pauses coaching during controlled examinations.",
        "permissions": ["assessment:grade", "session:read_institution"],
        "context_requirements": ["session_events", "rubric_definition", "sim_evidence", "session_mode"],
        "available_tools": ["review_patient_record", "evaluate_encounter_progress", "generate_rubric_coaching"],
        "communication_protocol": "educator_assessment_v1",
        "error_handling": "deterministic_educator_rubric_fallback",
        "escalation_mechanism": "flag_critical_safety_omission_in_debrief",
        "audit_logging": True,
    },
}


def init_agent_schema(db: sqlite3.Connection) -> None:
    """Create persistent tables for agent communications, tool executions, and inter-agent handoffs."""
    db.executescript("""
    CREATE TABLE IF NOT EXISTS agent_interactions (
      interaction_id TEXT PRIMARY KEY,
      session_id INTEGER NOT NULL,
      institution_id TEXT,
      actor_user_id TEXT,
      agent_id TEXT NOT NULL,
      sender_role TEXT NOT NULL,
      message TEXT NOT NULL,
      reply TEXT NOT NULL,
      tool_called TEXT,
      tool_result_json TEXT NOT NULL DEFAULT '{}',
      handoff_to_agent_id TEXT,
      handoff_note TEXT,
      model_used TEXT NOT NULL DEFAULT 'deterministic-clinical-engine',
      created_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_agent_interactions_session
      ON agent_interactions(session_id, created_at);
    CREATE INDEX IF NOT EXISTS idx_agent_interactions_institution
      ON agent_interactions(institution_id, created_at);
    """)


def calculate_news2(vitals: dict[str, Any], oxygen_active: bool = False) -> dict[str, Any]:
    """Calculate Royal College of Physicians NEWS2 early warning score from authoritative vitals."""
    rr = int(vitals.get("rr", 18))
    spo2 = int(vitals.get("spo2", 97))
    sbp = int(vitals.get("sbp", 120))
    hr = int(vitals.get("hr", 80))
    temp = float(vitals.get("temp", 37.0))

    score = 0
    breakdown = {}

    if rr <= 8 or rr >= 25:
        rr_s = 3
    elif 21 <= rr <= 24:
        rr_s = 2
    elif 9 <= rr <= 11:
        rr_s = 1
    else:
        rr_s = 0
    score += rr_s
    breakdown["respiratory_rate"] = rr_s

    if spo2 <= 91:
        spo2_s = 3
    elif 92 <= spo2 <= 93:
        spo2_s = 2
    elif 94 <= spo2 <= 95:
        spo2_s = 1
    else:
        spo2_s = 0
    score += spo2_s
    breakdown["spo2"] = spo2_s

    o2_s = 2 if oxygen_active else 0
    score += o2_s
    breakdown["supplemental_oxygen"] = o2_s

    if sbp <= 90 or sbp >= 220:
        sbp_s = 3
    elif 91 <= sbp <= 100:
        sbp_s = 2
    elif 101 <= sbp <= 110:
        sbp_s = 1
    else:
        sbp_s = 0
    score += sbp_s
    breakdown["systolic_bp"] = sbp_s

    if hr <= 40 or hr >= 131:
        hr_s = 3
    elif 111 <= hr <= 130:
        hr_s = 2
    elif (41 <= hr <= 50) or (91 <= hr <= 110):
        hr_s = 1
    else:
        hr_s = 0
    score += hr_s
    breakdown["heart_rate"] = hr_s

    if temp <= 35.0:
        t_s = 3
    elif temp >= 39.1:
        t_s = 2
    elif (35.1 <= temp <= 36.0) or (38.1 <= temp <= 39.0):
        t_s = 1
    else:
        t_s = 0
    score += t_s
    breakdown["temperature"] = t_s

    if score >= 7:
        risk = "HIGH (Urgent Senior / ICU Escalation Required)"
    elif score >= 5 or any(v == 3 for v in breakdown.values()):
        risk = "MEDIUM (Urgent Clinical Review Required)"
    else:
        risk = "LOW (Continue Routine Ward Monitoring)"

    return {"total": score, "risk_level": risk, "breakdown": breakdown}


def get_public_agent_registry(include_internal_prompts: bool = False) -> list[dict[str, Any]]:
    """Return the agent registry; strip private internal prompts unless authorized."""
    out = []
    for agent in AGENT_REGISTRY.values():
        item = dict(agent)
        if not include_internal_prompts:
            item.pop("system_instructions", None)
        out.append(item)
    return out


def _execute_agent_tool(
    agent_id: str,
    tool_name: str,
    tool_args: dict[str, Any],
    case: dict[str, Any],
    scn: dict[str, Any] | None,
    events: list[dict[str, Any]],
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Execute an authorized agent tool strictly through the deterministic clinical engine."""
    if not scn:
        scn = simulation.resolve_scenario(case["id"], case)
    st = simulation.replay(scn, events)
    cur = simulation.current_state(scn, st)
    oxy_active = "oxygen" in st["done"]

    if tool_name in ("measure_vitals", "notify_nurse"):
        news2 = calculate_news2(cur["vitals"], oxy_active)
        return (
            {
                "tool": tool_name,
                "vitals": cur["vitals"],
                "status": cur["status"],
                "sim_minute": cur["clock"],
                "news2": news2,
            },
            {"type": "sim_examine", "key": "measure:all", "finding": simulation.format_measure("all", cur["vitals"])},
        )

    if tool_name in ai_voice_safety.PROHIBITED_AI_MEDICATION_TOOLS:
        raise PermissionError(
            f"AI agent '{agent_id}' cannot independently prescribe, dispense, or authorize medication administration "
            f"via '{tool_name}'. Medication orders must go through authenticated clinical pharmacy/eMAR workflows."
        )

    if tool_name in (
        "start_oxygen",
        "start_fluids",
        "apply_monitoring",
        "escalate_deterioration",
        "request_senior_review",
    ):
        key_map = {
            "start_oxygen": "oxygen",
            "start_fluids": "fluids",
            "apply_monitoring": "monitoring",
            "escalate_deterioration": "escalate",
            "request_senior_review": "escalate",
        }
        intv_key = key_map.get(tool_name)
        if not intv_key:
            raise PermissionError(f"Unsupported intervention tool '{tool_name}'.")
        if intv_key in ai_voice_safety.PHARMACOLOGICAL_INTERVENTION_KEYS:
            raise PermissionError(
                f"AI agent '{agent_id}' cannot execute pharmacological intervention '{intv_key}'; use pharmacy/eMAR prescribing."
            )
        if intv_key not in scn["interventions"]:
            return ({"tool": tool_name, "executed": False, "reason": f"Intervention '{intv_key}' is not configured for this scenario."}, None)
        verdict = clinical_rules.validate_intervention(scn, case, intv_key, done_interventions=st["done"].keys())
        if not verdict.allowed:
            return (
                {
                    "tool": tool_name,
                    "executed": False,
                    "blocked_by_clinical_rules": True,
                    "code": verdict.code,
                    "reason": verdict.message,
                },
                None,
            )
        res = simulation.intervene(scn, st, intv_key)
        new_event = {"type": "sim_intervene", "key": intv_key, "label": res["label"], "via_agent": agent_id}
        updated_st = simulation.replay(scn, events + [new_event])
        updated_cur = simulation.current_state(scn, updated_st)
        return (
            {
                "tool": tool_name,
                "executed": True,
                "intervention": intv_key,
                "label": res["label"],
                "already_active": res["already"],
                "updated_state": updated_cur,
            },
            new_event,
        )

    if tool_name == "request_investigation":
        test_id = str(tool_args.get("test_id", "fbc")).strip().lower()
        indication = str(tool_args.get("indication", "Clinically indicated workup")).strip()
        test_cfg = (case.get("investigations") or {}).get(test_id)
        if not test_cfg:
            test_cfg = {
                "name": test_id,
                "result": "No case-specific result is configured for this test. It has not been performed in this simulation.",
                "interpretation": "Do not infer a diagnosis from an unavailable result.",
                "appropriate": False,
            }
        inv_event = {
            "type": "investigation",
            "test_id": test_id,
            "test_name": test_cfg["name"],
            "indication": indication,
            "result": test_cfg["result"],
            "interpretation": test_cfg["interpretation"],
            "appropriate": test_cfg["appropriate"],
            "via_agent": agent_id,
        }
        return (
            {
                "tool": "request_investigation",
                "executed": True,
                "test_id": test_id,
                "name": test_cfg["name"],
                "result": test_cfg["result"],
                "interpretation": test_cfg["interpretation"],
                "appropriate": test_cfg["appropriate"],
            },
            inv_event,
        )

    if tool_name == "review_patient_record":
        news2 = calculate_news2(cur["vitals"], oxy_active)
        return (
            {
                "tool": "review_patient_record",
                "executed": True,
                "patient_age": case.get("age"),
                "patient_sex": case.get("sex"),
                "vitals": cur["vitals"],
                "status": cur["status"],
                "news2": news2,
                "done_interventions": list(st["done"].keys()),
                "investigations_count": sum(1 for e in events if e.get("type") == "investigation"),
            },
            None,
        )

    if tool_name == "submit_clinical_note":
        note_text = str(tool_args.get("note") or "Clinical progress note recorded.").strip()[:1000]
        return (
            {"tool": "submit_clinical_note", "executed": True, "note": note_text},
            {"type": "clinical_note", "author_agent": agent_id, "note": note_text},
        )

    if tool_name == "request_patient_transfer":
        target_dept = str(tool_args.get("target_department") or "icu").strip().lower()
        return (
            {"tool": "request_patient_transfer", "executed": True, "target_department": target_dept},
            {"type": "transfer_request", "target_department": target_dept, "via_agent": agent_id},
        )

    if tool_name in ("screen_prescription_safety", "review_prescription"):
        medication = str(tool_args.get("medication", "")).strip()
        flags = clinical_rules.check_medication_contraindications(case, [medication], scn=scn) if medication else []
        return (
            {
                "tool": tool_name,
                "medication": medication,
                "safe": len(flags) == 0,
                "contraindication_flags": flags,
            },
            None,
        )

    return ({"tool": tool_name, "executed": True, "status": "completed"}, None)


def _deterministic_agent_reply(
    agent_id: str,
    message: str,
    case: dict[str, Any],
    sim_state: dict[str, Any],
    events: list[dict[str, Any]],
    mode: str,
    tool_output: dict[str, Any] | None,
) -> tuple[str, str | None, str | None]:
    """Generate a clinically grounded, role-authentic response using only authoritative state."""
    msg_lower = message.lower().strip()
    vitals = sim_state.get("vitals") or {}
    status = sim_state.get("status", "unstable")
    done = sim_state.get("done_interventions") or []
    oxy_active = "oxygen" in done
    news2 = calculate_news2(vitals, oxy_active)
    ordered_invs = [e for e in events if e.get("type") == "investigation"]
    exam_findings = [e for e in events if e.get("type") == "sim_examine"]
    chat_events = [e for e in events if e.get("type") == "chat"]

    handoff_to = None
    handoff_note = None

    if agent_id == "ai_patient":
        from main import fallback as patient_fallback
        reply = patient_fallback(case, message, sim_state)
        if sim_state.get("stage", 0) >= 1 and not oxy_active:
            handoff_to = "ai_nurse"
            handoff_note = "Patient is showing signs of clinical deterioration during interview."
        return (reply, handoff_to, handoff_note)

    if agent_id == "ai_nurse":
        v_str = (
            f"HR {vitals.get('hr', '—')}/min, BP {vitals.get('sbp', '—')}/{vitals.get('dbp', '—')} mmHg, "
            f"RR {vitals.get('rr', '—')}/min, SpO₂ {vitals.get('spo2', '—')}% "
            f"{'(on supplemental O₂)' if oxy_active else '(room air)'}, Temp {vitals.get('temp', '—')} °C"
        )
        if tool_output and tool_output.get("executed") and tool_output.get("intervention"):
            upd = tool_output.get("updated_state", {}).get("vitals", vitals)
            return (
                f"Staff Nurse Amina: I have carried out '{tool_output['label']}'. "
                f"Repeat bedside observations are now: HR {upd.get('hr')}/min, SpO₂ {upd.get('spo2')}%, "
                f"RR {upd.get('rr')}/min, BP {upd.get('sbp')}/{upd.get('dbp')} mmHg. "
                f"Patient status is currently '{tool_output.get('updated_state', {}).get('status', status)}'.",
                None,
                None,
            )
        if news2["total"] >= 7 and "escalate" not in done:
            handoff_to = "ai_senior_doctor"
            handoff_note = f"Automatic nursing trigger: Patient NEWS2 is {news2['total']} ({news2['risk_level']})."
        if any(w in msg_lower for w in ["vital", "obs", "news", "monitor", "status", "how is", "triage", "handover"]):
            if any(w in msg_lower for w in ["sbar", "handover", "transfer"]):
                return (
                    f"Staff Nurse Amina: For your SBAR handover—Situation: {case.get('age')}-year-old {case.get('sex')} "
                    f"presenting with '{case.get('title')}', currently {status} (NEWS2 {news2['total']}). "
                    f"Background: {case.get('facts', {}).get('onset', 'Acute presentation')}. "
                    f"Assessment: {v_str}. Let Dr. Eleanor Vance (Senior Consultant) know your recommendation.",
                    "ai_senior_doctor",
                    "Nurse Amina prepared bedside SBAR metrics for Senior Consultant review.",
                )
            return (
                f"Staff Nurse Amina: Current bedside observations at T+{sim_state.get('clock', 0)} min are: {v_str}. "
                f"Calculated NEWS2 score is {news2['total']} — {news2['risk_level']}. "
                f"Active interventions: {', '.join(done) if done else 'None started yet'}.",
                handoff_to,
                handoff_note,
            )
        return (
            f"Staff Nurse Amina: I am at the bedside. Current vitals: {v_str} (NEWS2: {news2['total']}). "
            f"20G IV access is patent. Let me know if you want me to start oxygen, run IV fluids, attach continuous monitoring, or collect blood samples.",
            handoff_to,
            handoff_note,
        )

    if agent_id == "ai_doctor":
        if mode == "exam":
            return (
                "Dr. David Mensah (Resident): Since this is a controlled examination, I cannot supply the differential "
                "or interpret the case for you. Tell me your clinical findings or orders and I will log them with the team.",
                None,
                None,
            )
        diffs = case.get("expected_differentials", [])
        invs_cfg = [v["name"] for v in case.get("investigations", {}).values() if v.get("appropriate")]
        ordered_names = [e.get("test_name") for e in ordered_invs]
        missing_invs = [name for name in invs_cfg if name not in ordered_names]
        findings_summary = (
            f"We have elicited {len(exam_findings)} physical exam finding(s) ({exam_findings[-1].get('finding')})"
            if exam_findings
            else "We have not yet completed a focused physical examination"
        )
        inv_summary = (
            f"Returned results so far: {'; '.join(e['test_name'] + ': ' + e['result'] for e in ordered_invs)}."
            if ordered_invs
            else "No laboratory or imaging results have been returned yet—definitive confirmation remains uncertain until indicated tests are ordered."
        )
        return (
            f"Dr. David Mensah (Resident): Reviewing our shared encounter context ({len(chat_events)} history question(s) asked; "
            f"current vitals HR {vitals.get('hr')}/min, BP {vitals.get('sbp')}/{vitals.get('dbp')} mmHg, SpO₂ {vitals.get('spo2')}% — status '{status}'). "
            f"{findings_summary}. {inv_summary} "
            f"Key differentials to prioritize include: {', '.join(diffs[:4]) if diffs else 'acute infectious or cardiopulmonary pathology'}. "
            + (f"Suggested next investigations: {', '.join(missing_invs[:3])}." if missing_invs else "All core indicated investigations have been ordered."),
            "ai_senior_doctor" if news2["total"] >= 7 and "escalate" not in done else None,
            "Resident recommends senior consultant review for high-acuity patient." if news2["total"] >= 7 and "escalate" not in done else None,
        )

    if agent_id == "ai_senior_doctor":
        missing_stabilization = []
        if int(vitals.get("spo2", 98)) < 93 and "oxygen" not in done:
            missing_stabilization.append("supplemental oxygen for hypoxaemia")
        if int(vitals.get("sbp", 120)) <= 92 and "fluids" not in done:
            missing_stabilization.append("IV fluid resuscitation for hypotension")
        if "ct" in msg_lower and (int(vitals.get("spo2", 98)) < 92 or int(vitals.get("sbp", 120)) < 95):
            missing_stabilization.append("DO NOT send an unstabilized hypoxic/hypotensive patient to the CT scanner")
        safety_warn = (
            f" CRITICAL SAFETY PRIORITY: Before further diagnostic delay, address {', and '.join(missing_stabilization)}!"
            if missing_stabilization
            else " Stabilization sequence is appropriate so far."
        )
        if mode == "exam":
            return (
                f"Dr. Eleanor Vance (Senior Consultant): I have received your escalation/handover at T+{sim_state.get('clock', 0)} min. "
                f"Patient status is {status} (NEWS2 {news2['total']}).{safety_warn} "
                f"Please document your final differential diagnosis and management plan for formal examination grading.",
                None,
                None,
            )
        expected_acts = "; ".join(case.get("expected_actions", [])[:3])
        return (
            f"Dr. Eleanor Vance (Senior Consultant): Thank you for escalating. The patient's NEWS2 is {news2['total']} ({status}, "
            f"SpO₂ {vitals.get('spo2')}%, BP {vitals.get('sbp')}/{vitals.get('dbp')} mmHg)."
            f"{safety_warn} Key priorities for this encounter are: {expected_acts}. "
            f"What is your leading working diagnosis and disposition plan (ICU vs Acute Medical Ward)?",
            None,
            None,
        )

    if agent_id == "ai_lab_scientist":
        if tool_output and tool_output.get("tool") == "request_investigation":
            return (
                f"Dr. Samuel Osei (Clinical Laboratory Scientist): Specimen processed for '{tool_output['name']}'. "
                f"Result: {tool_output['result']} ({tool_output['interpretation']}).",
                None,
                None,
            )
        if not ordered_invs:
            return (
                "Dr. Samuel Osei (Clinical Laboratory Scientist): No laboratory specimens have been ordered for this "
                "encounter yet. Result values are currently unavailable; please submit an investigation request with a clear clinical indication.",
                None,
                None,
            )
        summaries = [f"{inv['test_name']}: {inv['result']}" for inv in ordered_invs]
        critical_labs = [
            inv["test_name"]
            for inv in ordered_invs
            if any(k in inv.get("result", "").lower() for k in ["positive", "18.6", "145", "112", "128", "pending"])
        ]
        if critical_labs:
            handoff_to = "ai_doctor"
            handoff_note = f"Lab critical/priority notification for: {', '.join(critical_labs)}"
        return (
            f"Dr. Samuel Osei (Clinical Laboratory Scientist): We have processed {len(ordered_invs)} investigation(s) "
            f"for this session: {' | '.join(summaries)}. "
            + (f"Priority laboratory flag logged for: {', '.join(critical_labs)}." if critical_labs else "All quality controls passed."),
            handoff_to,
            handoff_note,
        )

    if agent_id == "ai_radiologist":
        imaging_ids = {"chest-xray", "ct-chest", "ct-head", "ct-trauma", "e-fast", "obstetric-ultrasound"}
        ordered_img = [inv for inv in ordered_invs if inv.get("test_id") in imaging_ids]
        if int(vitals.get("sbp", 120)) < 95 or int(vitals.get("spo2", 98)) < 90:
            stability_note = (
                " SAFETY NOTICE: Patient is physiologically unstable (SpO₂ "
                f"{vitals.get('spo2')}%, BP {vitals.get('sbp')}/{vitals.get('dbp')} mmHg). "
                "Portable bedside imaging (CXR / eFAST / ultrasound) is safe, but transferring an unstabilized patient to the CT scanner is contraindicated!"
            )
        else:
            stability_note = " Patient is stable for indicated departmental imaging."
        if not ordered_img:
            return (
                f"Dr. Priya Nair (Consultant Radiologist): No imaging studies have been ordered yet; imaging findings remain unknown until requested.{stability_note}",
                None,
                None,
            )
        rep = " | ".join(f"{img['test_name']}: {img['result']} ({img['interpretation']})" for img in ordered_img)
        return (
            f"Dr. Priya Nair (Consultant Radiologist): Structured Radiology Report — {rep}.{stability_note}",
            None,
            None,
        )

    if agent_id == "ai_pharmacist":
        flags = (tool_output or {}).get("contraindication_flags")
        if flags is None:
            flags = clinical_rules.check_medication_contraindications(case, [message])
        allergy_info = case.get("facts", {}).get("history", "Check patient allergy status before prescribing.")
        if flags:
            return (
                f"Dr. Jean-Luc Habimana (Clinical Pharmacist): ⚠ MEDICATION SAFETY INTERVENTION — "
                f"{' '.join(flags)} Patient history notes: '{allergy_info}'. Order held pending safe alternative!",
                "ai_senior_doctor",
                f"Pharmacist intercepted unsafe medication inquiry: {'; '.join(flags)}",
            )
        return (
            f"Dr. Jean-Luc Habimana (Clinical Pharmacist): I have reviewed the patient's profile ({case.get('age')}y, {case.get('sex')}). "
            f"History/Allergy record: '{allergy_info}'. No contraindications triggered in your query. "
            f"Ensure antimicrobial/antimalarial and fluid dosing follows current national guidelines and renal function.",
            None,
            None,
        )

    if agent_id == "ai_educator":
        if mode == "exam":
            return (
                "Prof. Claire Uwimana (OSCE Assessor): Examination mode is active. Formative coaching is paused until "
                "you submit your encounter.",
                None,
                None,
            )
        chat_count = len(chat_events)
        exam_count = len(exam_findings)
        inv_count = len(ordered_invs)
        intv_count = len(done)
        return (
            f"Prof. Claire Uwimana (Clinical Educator): Formative Progress Check — You have conducted {chat_count} "
            f"history question(s), {exam_count} physical exam manoeuvre(s), {intv_count} stabilization intervention(s), "
            f"and ordered {inv_count} investigation(s). "
            f"Learning objectives: {', '.join(case.get('expected_actions', [])[:3])}. "
            f"Avoid critical errors such as: {', '.join(case.get('critical_errors', [])[:2])}.",
            None,
            None,
        )

    return ("Clinical agent acknowledged your message.", None, None)


async def orchestrate_agent_turn(
    db: sqlite3.Connection,
    *,
    session_row: sqlite3.Row,
    case: dict[str, Any],
    agent_id: str,
    message: str,
    tool_call: str | None = None,
    tool_args: dict[str, Any] | None = None,
    actor_user_id: str | None = None,
    llm_config: tuple[str, str, str] | None = None,
) -> dict[str, Any]:
    """Execute a coordinated turn with a hospital AI agent, grounded in authoritative simulation state."""
    if agent_id not in AGENT_REGISTRY:
        raise ValueError(f"Unknown hospital agent '{agent_id}'.")

    init_agent_schema(db)
    agent = AGENT_REGISTRY[agent_id]
    sid = int(session_row["id"])
    mode = str(session_row["mode"] or "practice")
    events = encounter_ledger.get_events(db, sid)

    scn = simulation.resolve_scenario(case["id"], case)
    st = simulation.replay(scn, events)
    cur = simulation.current_state(scn, st)
    sim_state = {**cur, "done_interventions": list(st["done"].keys())}

    # 1. Auto-detect nursing/senior/pharmacist tool requests when spoken in natural language
    effective_tool = tool_call
    effective_args = dict(tool_args or {})
    msg_lower = message.lower()
    if agent_id == "ai_nurse" and not effective_tool:
        if any(k in msg_lower for k in ["start oxygen", "give oxygen", "put on oxygen", "15l", "non-rebreather"]):
            effective_tool = "start_oxygen"
        elif any(k in msg_lower for k in ["start fluid", "give fluid", "saline bolus", "iv fluid", "crystalloid"]):
            effective_tool = "start_fluids"
        elif any(k in msg_lower for k in ["attach monitor", "continuous monitor", "apply monitor"]):
            effective_tool = "apply_monitoring"
        elif any(k in msg_lower for k in ["check vital", "measure vital", "repeat obs", "take obs"]):
            effective_tool = "measure_vitals"
    elif agent_id == "ai_senior_doctor" and not effective_tool:
        if any(k in msg_lower for k in ["escalat", "senior review", "urgent help", "sbar", "icu", "admit", "transfer"]):
            effective_tool = "request_senior_review"
    elif agent_id == "ai_pharmacist" and not effective_tool:
        effective_tool = "screen_prescription_safety"
        effective_args.setdefault("medication", message)

    tool_output = None
    sim_event = None
    if effective_tool:
        if effective_tool in ai_voice_safety.PROHIBITED_AI_MEDICATION_TOOLS:
            raise PermissionError(
                f"AI agent '{agent_id}' cannot independently prescribe, dispense, or authorize medication administration."
            )
        if effective_tool not in agent["available_tools"]:
            raise PermissionError(f"Agent '{agent_id}' is not permitted to execute tool '{effective_tool}'.")
        if effective_tool in ("start_oxygen", "start_fluids", "apply_monitoring", "escalate_deterioration", "request_senior_review") and not actor_user_id:
            raise PermissionError("Clinical interventions require an authenticated human clinician actor; AI cannot act autonomously.")
        tool_output, sim_event = _execute_agent_tool(agent_id, effective_tool, effective_args, case, scn, events)
        if sim_event:
            encounter_ledger.append_event(
                db,
                sid,
                {"at": utc_now(), **sim_event},
                actor_user_id=actor_user_id,
                actor_role=agent_id,
            )
            events = encounter_ledger.get_events(db, sid)
            st = simulation.replay(scn, events)
            cur = simulation.current_state(scn, st)
            sim_state = {**cur, "done_interventions": list(st["done"].keys())}

    # 2. Generate agent reply (LLM if configured + grounded, deterministic clinical fallback otherwise)
    reply_text, handoff_to, handoff_note = _deterministic_agent_reply(
        agent_id, message, case, sim_state, events, mode, tool_output
    )
    model_used = "deterministic-clinical-engine"
    ai_service_status = "deterministic_engine"
    ai_unavailable_notice = None

    if llm_config and all(llm_config):
        phi_hits = ai_voice_safety.scan_for_prohibited_real_patient_phi(message)
        if phi_hits:
            ai_service_status = "phi_blocked_local_fallback"
            ai_unavailable_notice = (
                "External AI transmission skipped: potential real-patient identifier detected. "
                "Using local deterministic clinical simulation engine only."
            )
        else:
            llm_base, llm_key, llm_model = llm_config
            safe_context = {
                "patient_age": case.get("age"),
                "patient_sex": case.get("sex"),
                "appearance": case.get("appearance"),
                "authoritative_vitals": sim_state["vitals"],
                "physiological_status": sim_state["status"],
                "simulated_minute": sim_state["clock"],
                "completed_interventions": sim_state["done_interventions"],
                "ordered_investigations": [
                    {"name": e.get("test_name"), "result": e.get("result")}
                    for e in events
                    if e.get("type") == "investigation"
                ],
                "tool_executed": tool_output,
                "mode": mode,
            }
            if mode != "exam":
                safe_context["case_facts"] = case.get("facts")
                safe_context["expected_actions"] = case.get("expected_actions")
            sys_prompt = (
                f"{agent['system_instructions']}\n"
                f"CRITICAL SAFETY RULE: Use ONLY this authoritative clinical state: {json.dumps(safe_context)}. "
                "Never invent vital signs, lab results, or imaging findings. Never claim to independently prescribe, "
                "dispense, or administer medications. Keep response concise (2-4 sentences)."
            )
            url = llm_base if llm_base.endswith("/chat/completions") else llm_base + "/chat/completions"
            data, err_reason = await ai_voice_safety.post_json_with_retry(
                url,
                headers={"Authorization": f"Bearer {llm_key}"},
                json_payload={
                    "model": llm_model,
                    "messages": [
                        {"role": "system", "content": sys_prompt},
                        {"role": "user", "content": message},
                    ],
                    "temperature": 0.2,
                    "max_tokens": 220,
                },
                timeout_seconds=12.0,
                max_retries=1,
            )
            if data:
                try:
                    llm_text = str(data["choices"][0]["message"]["content"]).strip()
                except Exception:
                    llm_text = ""
                grounded, reject_reason = ai_voice_safety.validate_ai_response_grounding(
                    llm_text,
                    case=case,
                    sim_state=sim_state,
                    mode=mode,
                    agent_id=agent_id,
                )
                if grounded:
                    reply_text = llm_text[:1200]
                    model_used = "llm-grounded"
                    ai_service_status = "llm_grounded"
                else:
                    ai_service_status = "grounding_fallback"
                    ai_unavailable_notice = (
                        f"External AI output failed clinical grounding check ({reject_reason}); "
                        "reverted safely to deterministic clinical response."
                    )
            else:
                ai_service_status = "provider_unavailable_fallback"
                ai_unavailable_notice = (
                    f"External AI provider temporarily unavailable ({err_reason}); "
                    "continuing safely with deterministic clinical simulation response."
                )

    interaction_id = "agt-" + secrets.token_hex(8)
    created_at = utc_now()
    db.execute(
        """INSERT INTO agent_interactions(
             interaction_id, session_id, institution_id, actor_user_id, agent_id,
             sender_role, message, reply, tool_called, tool_result_json,
             handoff_to_agent_id, handoff_note, model_used, created_at
           ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            interaction_id,
            sid,
            session_row["institution_id"] if "institution_id" in session_row.keys() else None,
            actor_user_id,
            agent_id,
            "clinician_learner",
            message,
            reply_text,
            effective_tool,
            json.dumps(tool_output or {}),
            handoff_to,
            handoff_note,
            model_used,
            created_at,
        ),
    )

    # Also record in session event log for educator audit trail (if ai_patient, record as 'chat' so clock advances +0.5m)
    if agent_id == "ai_patient":
        encounter_ledger.append_event(
            db,
            sid,
            {
                "at": created_at,
                "type": "chat",
                "student_message": message,
                "patient_reply": reply_text,
            },
            actor_user_id=actor_user_id,
        )
    else:
        encounter_ledger.append_event(
            db,
            sid,
            {
                "at": created_at,
                "type": "agent_consult",
                "agent_id": agent_id,
                "agent_name": agent["name"],
                "message": message[:300],
                "reply": reply_text[:500],
                "tool_called": effective_tool,
            },
            actor_user_id=actor_user_id,
        )
    events = encounter_ledger.get_events(db, sid)

    st_final = simulation.replay(scn, events)
    cur_final = simulation.current_state(scn, st_final)
    sim_state = {**cur_final, "done_interventions": list(st_final["done"].keys())}
    news2 = calculate_news2(sim_state["vitals"], "oxygen" in sim_state["done_interventions"])

    ordered_inv_names = [e.get("test_name") for e in events if e.get("type") == "investigation"]
    uncertainty_notes = []
    if not ordered_inv_names:
        uncertainty_notes.append("No laboratory or imaging investigations have been ordered yet; diagnostic confirmation requires targeted testing.")
    if not any(e.get("type") == "sim_examine" for e in events):
        uncertainty_notes.append("Physical examination findings have not yet been elicited at the bedside.")

    return {
        "interaction_id": interaction_id,
        "session_id": sid,
        "agent": {
            "agent_id": agent_id,
            "name": agent["name"],
            "role": agent["role"],
            "title": agent["title"],
            "department": agent["department"],
            "permitted_actions": agent["permitted_actions"],
            "knowledge_boundary": agent["knowledge_boundary"],
        },
        "reply": reply_text,
        "structured_assessment": {
            "patient_status": sim_state["status"],
            "sim_minute": sim_state["clock"],
            "news2_score": news2["total"],
            "news2_risk": news2["risk_level"],
            "active_interventions": sim_state["done_interventions"],
            "known_findings_count": sum(1 for e in events if e.get("type") == "sim_examine"),
            "ordered_investigations": ordered_inv_names,
            "uncertainty_notes": uncertainty_notes,
        },
        "tool_called": effective_tool,
        "tool_result": tool_output,
        "handoff": (
            {"from_agent_id": agent_id, "to_agent_id": handoff_to, "note": handoff_note}
            if handoff_to
            else None
        ),
        "state": sim_state,
        "news2": news2,
        "model": model_used,
        "ai_service_status": ai_service_status,
        "ai_unavailable_notice": ai_unavailable_notice,
        "ai_can_modify_physiology": False,
        "ai_can_authorize_medications": False,
        "created_at": created_at,
    }
