"""Integrated Hospital Workflow Engine for Bestie Clinical Sim.

Covers:
1. Synthetic Patient Registration & Demographics (MRN, Encounter History)
2. Emergency Department Arrival, Triage & NEWS2/ESI Priority Classification
3. Investigation Catalogue, Specimen Tracking & Critical Result Alerts
4. Hospital Formulary, Prescription Validation (Allergy/Pregnancy/Renal), Pharmacist Review & eMAR Administration
5. Inpatient Bed Allocation, Admissions, Department Transfers, Ward Rounds, SBAR Handover & Discharge
6. Real-Time Hospital Overview Census & Clinical Communications
"""
from __future__ import annotations

import json
import secrets
import sqlite3
from datetime import datetime, timezone
from typing import Any

import clinical_rules
import encounter_ledger
import medication_safety
import simulation
from agents import calculate_news2
from identity import write_audit_event


class WorkflowTransitionError(ValueError):
    """Raised when an invalid or clinically unsafe hospital workflow transition is attempted."""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


WORKFLOW_STAGES: list[dict[str, Any]] = [
    {
        "stage_number": 1,
        "stage_id": "registration",
        "title": "Patient Registration",
        "starting_condition": "Patient presents to hospital reception or emergency triage desk.",
        "authorized_actors": ["medical_student", "nursing_student", "nurse", "doctor", "senior_doctor", "hospital_admin"],
        "required_information": ["mrn", "full_name", "age", "sex", "allergies", "chief_complaint"],
        "valid_transitions": ["emergency_arrival"],
        "failure_and_escalation": "Unidentified or critically unwell patients receive temporary emergency MRN and immediate resuscitation bay allocation.",
    },
    {
        "stage_number": 2,
        "stage_id": "emergency_arrival",
        "title": "Emergency Arrival or Outpatient Presentation",
        "starting_condition": "Patient registered and assigned to Emergency Resuscitation Bay, Ward, or Clinic.",
        "authorized_actors": ["medical_student", "nursing_student", "nurse", "doctor", "senior_doctor"],
        "required_information": ["session_id", "case_id", "assigned_bed_id", "opening_presentation"],
        "valid_transitions": ["triage", "nursing_assessment"],
        "failure_and_escalation": "Immediate ABCDE life-threat triggers direct Resuscitation Team activation.",
    },
    {
        "stage_number": 3,
        "stage_id": "triage",
        "title": "Emergency Triage & Priority Classification",
        "starting_condition": "Patient arrived in Emergency Department or clinical reception area.",
        "authorized_actors": ["medical_student", "nursing_student", "nurse", "doctor", "senior_doctor"],
        "required_information": ["priority_level", "news2_score", "chief_complaint", "nursing_note"],
        "valid_transitions": ["nursing_assessment", "doctor_consultation"],
        "failure_and_escalation": "NEWS2 >= 7 or Red P1 priority triggers mandatory automatic handoff alert to Senior Consultant.",
    },
    {
        "stage_number": 4,
        "stage_id": "nursing_assessment",
        "title": "Bedside Nursing Assessment",
        "starting_condition": "Patient placed in clinical bay/bed requiring baseline physiological observations and nursing care.",
        "authorized_actors": ["nursing_student", "nurse", "medical_student", "doctor", "senior_doctor"],
        "required_information": ["vital_signs", "news2_score", "airway_breathing_circulation_status"],
        "valid_transitions": ["doctor_consultation", "clinical_examination", "medication_treatment"],
        "failure_and_escalation": "Hypoxaemia (SpO2 < 92%) or hypotension (SBP <= 90 mmHg) requires immediate oxygen/IV access and doctor notification.",
    },
    {
        "stage_number": 5,
        "stage_id": "doctor_consultation",
        "title": "Doctor Consultation & Focused History",
        "starting_condition": "Initial triage/nursing observations recorded or parallel resuscitation initiated.",
        "authorized_actors": ["medical_student", "doctor", "senior_doctor", "nursing_student"],
        "required_information": ["presenting_complaint_history", "socrates_pain_or_symptom_analysis", "allergies_and_medications"],
        "valid_transitions": ["clinical_examination", "investigation_ordering", "medication_treatment"],
        "failure_and_escalation": "If patient is too breathless or obtunded to give full history, prioritize ABCDE stabilization and collateral history.",
    },
    {
        "stage_number": 6,
        "stage_id": "clinical_examination",
        "title": "Targeted Physical Examination",
        "starting_condition": "Bedside consultation underway.",
        "authorized_actors": ["medical_student", "nursing_student", "nurse", "doctor", "senior_doctor"],
        "required_information": ["general_inspection", "targeted_system_examination_findings"],
        "valid_transitions": ["investigation_ordering", "medication_treatment", "clinical_review"],
        "failure_and_escalation": "Life-threatening examination finding (e.g. tension pneumothorax, airway soot/stridor, shock) mandates immediate intervention before non-urgent imaging.",
    },
    {
        "stage_number": 7,
        "stage_id": "investigation_ordering",
        "title": "Investigation Ordering (Lab & Radiology)",
        "starting_condition": "Clinical assessment identifies specific diagnostic questions with documented clinical indications.",
        "authorized_actors": ["medical_student", "doctor", "senior_doctor", "nurse"],
        "required_information": ["test_id", "clinical_indication"],
        "valid_transitions": ["lab_radiology_processing"],
        "failure_and_escalation": "Unindicated CT transfers in unstable patients are flagged as critical safety errors; stabilize ABCs first.",
    },
    {
        "stage_number": 8,
        "stage_id": "lab_radiology_processing",
        "title": "Laboratory & Radiology Specimen Processing",
        "starting_condition": "Investigation order submitted with specimen/imaging modality details.",
        "authorized_actors": ["lab_scientist", "radiologist", "medical_student", "doctor", "senior_doctor"],
        "required_information": ["order_id", "specimen", "status", "result", "is_critical"],
        "valid_transitions": ["clinical_review"],
        "failure_and_escalation": "Critical laboratory or imaging results generate high-priority clinical alerts requiring clinician acknowledgment.",
    },
    {
        "stage_number": 9,
        "stage_id": "clinical_review",
        "title": "Clinical Review & Structured SOAP Documentation",
        "starting_condition": "History, examination, and/or investigation results available for synthesis.",
        "authorized_actors": ["medical_student", "nursing_student", "nurse", "doctor", "senior_doctor"],
        "required_information": ["subjective", "objective", "assessment", "plan"],
        "valid_transitions": ["diagnosis_management", "medication_treatment"],
        "failure_and_escalation": "Incomplete documentation or unacknowledged critical results are flagged during senior review.",
    },
    {
        "stage_number": 10,
        "stage_id": "diagnosis_management",
        "title": "Differential Diagnosis & Management Planning",
        "starting_condition": "Clinical findings synthesized into working diagnosis and prioritized differentials.",
        "authorized_actors": ["medical_student", "doctor", "senior_doctor"],
        "required_information": ["working_diagnosis", "differential_diagnosis", "management_plan"],
        "valid_transitions": ["medication_treatment", "monitoring_reassessment", "disposition_decision"],
        "failure_and_escalation": "Diagnostic uncertainty in an unstable patient requires Senior Consultant review.",
    },
    {
        "stage_number": 11,
        "stage_id": "medication_treatment",
        "title": "Prescribing, Pharmacist Verification & eMAR Administration",
        "starting_condition": "Therapeutic intervention or medication indicated for stabilization or definitive treatment.",
        "authorized_actors": ["medical_student", "doctor", "senior_doctor", "pharmacist", "nurse", "nursing_student"],
        "required_information": ["med_id", "dose", "route", "frequency", "indication", "pharmacist_verification", "emar_status"],
        "valid_transitions": ["monitoring_reassessment"],
        "failure_and_escalation": "Contraindicated prescriptions (allergy, pregnancy fetotoxicity, renal toxicity) are blocked by the Clinical Pharmacist and cannot be administered on the eMAR.",
    },
    {
        "stage_number": 12,
        "stage_id": "monitoring_reassessment",
        "title": "Physiological Monitoring & Reassessment",
        "starting_condition": "Initial resuscitation or treatment administered; patient requires repeat observations to verify response.",
        "authorized_actors": ["medical_student", "nursing_student", "nurse", "doctor", "senior_doctor"],
        "required_information": ["repeat_vitals", "updated_news2", "physiological_trend"],
        "valid_transitions": ["disposition_decision", "handover"],
        "failure_and_escalation": "Failure to improve or physiological deterioration triggers senior escalation and ICU/HDU referral.",
    },
    {
        "stage_number": 13,
        "stage_id": "disposition_decision",
        "title": "Admission, Transfer, Referral, or Discharge Decision",
        "starting_condition": "Patient assessed, treated, and reassessed for safe clinical disposition.",
        "authorized_actors": ["medical_student", "doctor", "senior_doctor"],
        "required_information": ["disposition_action", "to_department", "allocated_bed"],
        "valid_transitions": ["handover"],
        "failure_and_escalation": "SAFETY GATE: Unstable patients (NEWS2 >= 5, SpO2 < 92%, SBP <= 90 or >= 160 mmHg) CANNOT be discharged home; attempting discharge is blocked.",
    },
    {
        "stage_number": 14,
        "stage_id": "handover",
        "title": "Structured SBAR Clinical Handover",
        "starting_condition": "Disposition or escalation decision ready for communication to receiving team/consultant.",
        "authorized_actors": ["medical_student", "nursing_student", "nurse", "doctor", "senior_doctor"],
        "required_information": ["situation", "background", "assessment", "recommendation", "senior_response"],
        "valid_transitions": ["clinical_debriefing"],
        "failure_and_escalation": "Incomplete SBAR handover is critiqued by the Senior Consultant with specific safety feedback.",
    },
    {
        "stage_number": 15,
        "stage_id": "clinical_debriefing",
        "title": "Clinical Debriefing & Formative Assessment",
        "starting_condition": "Clinical encounter ready for completion and educator/AI rubric debriefing.",
        "authorized_actors": ["medical_student", "nursing_student", "educator", "clinical_supervisor"],
        "required_information": ["differential_submitted", "final_diagnosis_submitted", "management_submitted", "reflection", "simulation_evidence"],
        "valid_transitions": [],
        "failure_and_escalation": "Critical safety omissions are highlighted in the post-encounter debrief report and portfolio.",
    },
]


INVESTIGATION_CATALOGUE: list[dict[str, Any]] = [
    {"id": "pulse-ox", "name": "Pulse oximetry", "category": "Bedside / Point-of-Care", "specimen": "Non-invasive finger sensor", "turnaround": "Immediate"},
    {"id": "blood-gas", "name": "Blood gas and co-oximetry", "category": "Bedside / Point-of-Care", "specimen": "Heparinized arterial blood syringe", "turnaround": "2 min"},
    {"id": "glucose", "name": "Blood glucose", "category": "Bedside / Point-of-Care", "specimen": "Capillary / venous blood", "turnaround": "1 min"},
    {"id": "malaria-rdt", "name": "Malaria rapid diagnostic test", "category": "Microbiology & Parasitology", "specimen": "EDTA whole blood", "turnaround": "15 min"},
    {"id": "malaria-microscopy", "name": "Thick/thin blood film for malaria", "category": "Microbiology & Parasitology", "specimen": "Giemsa stained blood smear", "turnaround": "30 min"},
    {"id": "fbc", "name": "Full blood count (FBC)", "category": "Haematology", "specimen": "EDTA purple-top tube", "turnaround": "20 min"},
    {"id": "renal-electrolytes", "name": "Renal function and electrolytes", "category": "Clinical Biochemistry", "specimen": "SST gold-top tube", "turnaround": "25 min"},
    {"id": "lft-renal", "name": "Liver and renal function", "category": "Clinical Biochemistry", "specimen": "SST gold-top tube", "turnaround": "25 min"},
    {"id": "blood-culture", "name": "Blood cultures", "category": "Microbiology & Parasitology", "specimen": "Aerobic + anaerobic culture bottles", "turnaround": "Preliminary"},
    {"id": "urinalysis", "name": "Urinalysis and microscopy", "category": "Microbiology & Parasitology", "specimen": "Mid-stream urine container", "turnaround": "10 min"},
    {"id": "urine-protein", "name": "Urine protein assessment", "category": "Clinical Biochemistry", "specimen": "Spot urine container", "turnaround": "10 min"},
    {"id": "chest-xray", "name": "Chest X-ray", "category": "Diagnostic Radiology", "specimen": "Portable / PA digital radiograph", "turnaround": "15 min"},
    {"id": "e-fast", "name": "eFAST ultrasound", "category": "Bedside Ultrasound", "specimen": "Point-of-care thoracic/abdominal scan", "turnaround": "5 min"},
    {"id": "obstetric-ultrasound", "name": "Obstetric ultrasound / fetal assessment", "category": "Obstetric Imaging", "specimen": "Transabdominal fetal biometric/Doppler scan", "turnaround": "15 min"},
    {"id": "ct-chest", "name": "CT chest", "category": "Diagnostic Radiology", "specimen": "Helical thoracic CT (requires patient stability)", "turnaround": "30 min"},
    {"id": "ct-head", "name": "CT head", "category": "Diagnostic Radiology", "specimen": "Non-contrast cranial CT (requires patient stability)", "turnaround": "30 min"},
    {"id": "ct-trauma", "name": "CT trauma series", "category": "Diagnostic Radiology", "specimen": "Whole-body trauma CT (requires hemodynamic stability)", "turnaround": "30 min"},
    {"id": "ecg-12lead", "name": "12-Lead Electrocardiogram (ECG)", "category": "Cardiology / Bedside", "specimen": "12-lead surface electrode recording", "turnaround": "2 min"},
    {"id": "troponin", "name": "High-sensitivity Cardiac Troponin I", "category": "Clinical Biochemistry", "specimen": "Lithium heparin / SST blood tube", "turnaround": "20 min"},
    {"id": "urine-ketones", "name": "Urine & capillary ketones", "category": "Bedside / Point-of-Care", "specimen": "Capillary blood / spot urine", "turnaround": "2 min"},
    {"id": "stool-microscopy", "name": "Stool microscopy, culture & rotavirus antigen", "category": "Microbiology & Parasitology", "specimen": "Fresh stool container", "turnaround": "30 min"},
    {"id": "group-save-crossmatch", "name": "ABO/Rh Group, Screen & Emergency Crossmatch", "category": "Transfusion Medicine / Blood Bank", "specimen": "Pink-top EDTA transfusion sample", "turnaround": "10 min"},
    {"id": "coagulation-screen", "name": "Coagulation profile (PT/INR, APTT, Fibrinogen)", "category": "Haematology", "specimen": "Citrate blue-top tube", "turnaround": "20 min"},
    {"id": "crp", "name": "C-Reactive Protein (CRP)", "category": "Clinical Biochemistry", "specimen": "SST gold-top tube", "turnaround": "15 min"},
    {"id": "abdominal-ultrasound", "name": "Focused Abdominal & Pelvic Ultrasound", "category": "Diagnostic Radiology", "specimen": "Graded-compression right iliac fossa & pelvic scan", "turnaround": "15 min"},
    {"id": "renal-ultrasound", "name": "Renal & Urinary Tract Ultrasound", "category": "Diagnostic Radiology", "specimen": "Bedside renal ultrasonography", "turnaround": "15 min"},
]

PHARMACY_CATALOGUE: list[dict[str, Any]] = [
    {
        "med_id": "oxygen-15l",
        "name": "Supplemental Oxygen (High-Flow Non-Rebreather)",
        "category": "Emergency Resuscitation & Airway",
        "default_dose": "15 L/min",
        "route": "Inhaled (NRB Mask)",
        "indication": "Acute hypoxaemia, respiratory distress, sepsis, trauma, or carbon monoxide/inhalation injury",
        "sim_intervention": "oxygen",
        "cautions": "Titrate to target SpO2 94-98% (or 88-92% in chronic hypercapnic respiratory failure).",
    },
    {
        "med_id": "iv-nacl-500",
        "name": "0.9% Sodium Chloride (Normal Saline) IV Bolus",
        "category": "Intravenous Fluids & Resuscitation",
        "default_dose": "500 mL STAT over 15 min",
        "route": "IV",
        "indication": "Hypotension, sepsis resuscitation, hypovolaemic shock, dehydration",
        "sim_intervention": "fluids",
        "cautions": "Reassess lung bases, heart rate, and blood pressure after each 250-500 mL bolus; caution in pre-eclampsia.",
    },
    {
        "med_id": "iv-hartmanns-1000",
        "name": "Compound Sodium Lactate (Hartmann's / Ringer's Lactate)",
        "category": "Intravenous Fluids & Resuscitation",
        "default_dose": "1000 mL (Parkland / Trauma Resuscitation)",
        "route": "IV",
        "indication": "Major thermal burns resuscitation (Parkland formula), trauma resuscitation",
        "sim_intervention": "fluids",
        "cautions": "Monitor urine output (target 0.5-1 mL/kg/hr).",
    },
    {
        "med_id": "artemether-lumefantrine",
        "name": "Artemether-Lumefantrine (ACT 20/120 mg)",
        "category": "Antimalarials & Infectious Diseases",
        "default_dose": "4 tablets (80/480 mg) at 0, 8, 24, 36, 48, 60h",
        "route": "PO",
        "indication": "Uncomplicated Plasmodium falciparum malaria confirmed by RDT or microscopy",
        "sim_intervention": "antimalarials",
        "cautions": "Administer with food/milk to optimize absorption; switch to IV Artesunate if severe malaria features develop.",
    },
    {
        "med_id": "iv-ceftriaxone",
        "name": "Ceftriaxone (3rd-Generation Cephalosporin)",
        "category": "Antimicrobials",
        "default_dose": "2 g STAT (or 50-80 mg/kg in pediatrics)",
        "route": "IV",
        "indication": "Severe community-acquired pneumonia, sepsis, bacterial meningitis",
        "sim_intervention": "antibiotics",
        "cautions": "Verify beta-lactam/severe penicillin anaphylaxis history before administration.",
    },
    {
        "med_id": "iv-co-amoxiclav",
        "name": "Co-Amoxiclav (Amoxicillin + Clavulanic Acid)",
        "category": "Antimicrobials",
        "default_dose": "1.2 g every 8 hours",
        "route": "IV",
        "indication": "Community-acquired pneumonia, respiratory and soft-tissue infections",
        "sim_intervention": "antibiotics",
        "cautions": "CONTRAINDICATED in patients with Penicillin allergy.",
    },
    {
        "med_id": "penicillin-g",
        "name": "Benzylpenicillin (Penicillin G)",
        "category": "Antimicrobials",
        "default_dose": "2.4 MU IV STAT (1.2-2.4 g every 4-6 hours)",
        "route": "IV",
        "indication": "Penicillin-susceptible streptococcal or meningococcal infection (only when penicillin allergy is excluded)",
        "sim_intervention": "antibiotics",
        "cautions": "CONTRAINDICATED in patients with Penicillin or severe beta-lactam allergy.",
    },
    {
        "med_id": "po-amoxicillin-peds",
        "name": "Amoxicillin Dispersible Tablets (Pediatric)",
        "category": "Antimicrobials",
        "default_dose": "40 mg/kg/dose BD (560 mg BD for 14 kg child)",
        "route": "PO",
        "indication": "First-line WHO/IMCI treatment for pediatric pneumonia",
        "sim_intervention": "antibiotics",
        "cautions": "Confirm child weight (kg) and absence of penicillin allergy.",
    },
    {
        "med_id": "iv-gentamicin",
        "name": "Gentamicin (Aminoglycoside)",
        "category": "Antimicrobials",
        "default_dose": "5 mg/kg IV once daily (requires renal eGFR adjustment)",
        "route": "IV",
        "indication": "Gram-negative sepsis adjunct",
        "sim_intervention": "antibiotics",
        "cautions": "NEPHROTOXIC: Requires dose adjustment and therapeutic drug monitoring in renal impairment / elevated creatinine.",
    },
    {
        "med_id": "iv-labetalol",
        "name": "Labetalol Hydrochloride",
        "category": "Obstetric & Hypertensive Emergencies",
        "default_dose": "20 mg IV slow bolus (or 200 mg PO)",
        "route": "IV / PO",
        "indication": "Severe hypertension in pregnancy / pre-eclampsia (BP >= 160/110 mmHg)",
        "sim_intervention": "labetalol",
        "cautions": "Avoid in asthma or severe bradycardia; monitor maternal BP and fetal CTG continuously.",
    },
    {
        "med_id": "iv-mgso4",
        "name": "Magnesium Sulfate (MgSO4) Eclampsia Protocol",
        "category": "Obstetric & Hypertensive Emergencies",
        "default_dose": "4 g IV loading dose over 15-20 min, then 1 g/hr infusion",
        "route": "IV",
        "indication": "Prevention and treatment of seizures in severe pre-eclampsia / eclampsia",
        "sim_intervention": "magnesium_sulfate",
        "cautions": "Monitor respiratory rate, patellar reflexes, and urine output; keep Calcium Gluconate 10% antidote at bedside.",
    },
    {
        "med_id": "po-enalapril",
        "name": "Enalapril Maleate (ACE Inhibitor)",
        "category": "Cardiovascular",
        "default_dose": "5 mg once daily",
        "route": "PO",
        "indication": "Chronic hypertension / heart failure (non-pregnant adults)",
        "sim_intervention": None,
        "cautions": "STRICTLY CONTRAINDICATED IN PREGNANCY (fetotoxic / teratogenic) and acute kidney injury.",
    },
    {
        "med_id": "iv-morphine",
        "name": "Morphine Sulfate Titrated Analgesia",
        "category": "Analgesics & Supportive Care",
        "default_dose": "2-5 mg IV slow titration",
        "route": "IV",
        "indication": "Severe acute pain in thermal burns or major trauma",
        "sim_intervention": "analgesia",
        "cautions": "Monitor respiratory rate and sedation score; keep Naloxone available.",
    },
    {
        "med_id": "po-paracetamol",
        "name": "Paracetamol (Acetaminophen)",
        "category": "Analgesics & Supportive Care",
        "default_dose": "1 g PO/IV (or 15 mg/kg in pediatrics)",
        "route": "PO / IV",
        "indication": "Fever (pyrexia), headache, pleuritic or musculoskeletal pain",
        "sim_intervention": "antipyretics",
        "cautions": "Do not exceed 4 g/24h in adults or 60 mg/kg/day in children.",
    },
    {
        "med_id": "po-aspirin-300",
        "name": "Aspirin Antiplatelet Loading Dose",
        "category": "Cardiovascular & Acute Coronary Syndrome",
        "default_dose": "300 mg chewed STAT",
        "route": "PO (Chewed)",
        "indication": "Acute coronary syndrome / STEMI antiplatelet loading",
        "sim_intervention": "aspirin_antiplatelet",
        "cautions": "Avoid in active gastrointestinal bleeding or true aspirin anaphylaxis.",
    },
    {
        "med_id": "sl-gtn-400",
        "name": "Glyceryl Trinitrate (GTN) Sublingual Spray/Tablet",
        "category": "Cardiovascular & Acute Coronary Syndrome",
        "default_dose": "400 mcg sublingually",
        "route": "Sublingual",
        "indication": "Acute ischaemic chest pain in ACS / left ventricular failure",
        "sim_intervention": "nitrates",
        "cautions": "CONTRAINDICATED in hypotension (SBP < 90 mmHg) or right ventricular infarction.",
    },
    {
        "med_id": "iv-insulin-actrapid",
        "name": "Soluble Human Insulin (Fixed-Rate IV DKA Infusion)",
        "category": "Endocrinology & Metabolic Emergencies",
        "default_dose": "0.1 units/kg/hr IV infusion",
        "route": "IV Infusion",
        "indication": "Diabetic ketoacidosis (DKA) ketonaemia and acidosis resolution",
        "sim_intervention": "insulin_infusion",
        "cautions": "Ensure serum potassium is >= 3.5 mmol/L before initiating insulin infusion; co-administer potassium replacement.",
    },
    {
        "med_id": "iv-oxytocin-pph",
        "name": "Oxytocin Uterotonic Protocol",
        "category": "Obstetric & Hypertensive Emergencies",
        "default_dose": "5-10 IU slow IV/IM + 40 IU in 500 mL crystalloid infusion",
        "route": "IV / IM",
        "indication": "First-line prevention and treatment of uterine atony in postpartum haemorrhage (PPH)",
        "sim_intervention": "uterine_massage_oxytocin",
        "cautions": "Avoid rapid undiluted IV bolus in haemodynamically unstable patients.",
    },
    {
        "med_id": "iv-tranexamic-acid",
        "name": "Tranexamic Acid (TXA) Antifibrinolytic",
        "category": "Emergency Resuscitation & Haemorrhage",
        "default_dose": "1 g IV over 10 minutes",
        "route": "IV",
        "indication": "Major trauma haemorrhage (CRASH-2) and postpartum haemorrhage (WOMAN trial) within 3 hours",
        "sim_intervention": "tranexamic_acid",
        "cautions": "Administer within 3 hours of bleeding onset.",
    },
    {
        "med_id": "iv-dextrose-10-peds",
        "name": "10% Dextrose Pediatric Hypoglycaemia Bolus",
        "category": "Pediatric Resuscitation",
        "default_dose": "2-5 mL/kg IV slow push",
        "route": "IV",
        "indication": "Acute paediatric hypoglycaemia (blood glucose < 3.0 mmol/L)",
        "sim_intervention": "dextrose_bolus",
        "cautions": "Recheck capillary blood glucose 15 minutes post-bolus and maintain enteral/IV glucose supply.",
    },
]

DEFAULT_BEDS: list[tuple[str, str, str, str, str | None]] = [
    ("RESUS-01", "resus", "Emergency Resuscitation", "Resus Bay 01", "respiratory-severe-001"),
    ("RESUS-02", "resus", "Emergency Resuscitation", "Resus Bay 02", "trauma-001"),
    ("RESUS-03", "resus", "Emergency Resuscitation", "Resus Bay 03", "burn-001"),
    ("RESUS-04", "resus", "Emergency Resuscitation", "Resus Bay 04", "acs-stemi-001"),
    ("RESUS-05", "resus", "Emergency Resuscitation", "Resus Bay 05", None),
    ("MED-11", "medical", "Acute Medical Ward", "Bed 11", "malaria-001"),
    ("MED-12", "medical", "Acute Medical Ward", "Bed 12", "dka-001"),
    ("MED-13", "medical", "Acute Medical Ward", "Bed 13", "sepsis-urosepsis-001"),
    ("MED-14", "medical", "Acute Medical Ward", "Bed 14", None),
    ("SURG-01", "surgery", "General & Trauma Surgery Ward", "Surgical Bed 01", "surgical-abdomen-001"),
    ("SURG-02", "surgery", "General & Trauma Surgery Ward", "Surgical Bed 02", None),
    ("ICU-01", "icu", "Intensive Care Unit (ICU)", "ICU Bed 01", None),
    ("ICU-02", "icu", "Intensive Care Unit (ICU)", "ICU Bed 02", None),
    ("OBS-05", "obs", "Maternity & High-Risk Obstetrics", "Obs Bed 05", "pregnancy-001"),
    ("OBS-06", "obs", "Maternity & High-Risk Obstetrics", "Obs Bed 06", "pph-001"),
    ("OBS-07", "obs", "Maternity & High-Risk Obstetrics", "Obs Bed 07", None),
    ("PEDS-08", "peds", "Pediatric Acute Unit", "Peds Bed 08", "pediatric-001"),
    ("PEDS-09", "peds", "Pediatric Acute Unit", "Peds Bed 09", "peds-dehydration-001"),
    ("PEDS-10", "peds", "Pediatric Acute Unit", "Peds Bed 10", None),
    ("RAD-01", "rad", "Diagnostic Radiology & PACS", "Imaging Suite 01", None),
]

DEFAULT_PATIENT_PROFILES: dict[str, dict[str, str]] = {
    "respiratory-severe-001": {
        "mrn": "MRN-2026-0101",
        "full_name": "John Smith",
        "allergies": "Penicillin (rash)",
        "triage_priority": "P1 - Immediate (Red)",
        "department": "resus",
        "bed_id": "RESUS-01",
    },
    "malaria-001": {
        "mrn": "MRN-2026-0102",
        "full_name": "Amina Diallo",
        "allergies": "No Known Drug Allergies (NKDA)",
        "triage_priority": "P3 - Urgent (Yellow)",
        "department": "medical",
        "bed_id": "MED-11",
    },
    "burn-001": {
        "mrn": "MRN-2026-0103",
        "full_name": "Michael Vance",
        "allergies": "No Known Drug Allergies (NKDA)",
        "triage_priority": "P1 - Immediate (Red)",
        "department": "resus",
        "bed_id": "RESUS-03",
    },
    "trauma-001": {
        "mrn": "MRN-2026-0104",
        "full_name": "Elena Rostova",
        "allergies": "Unknown (Acute Trauma)",
        "triage_priority": "P1 - Immediate (Red)",
        "department": "resus",
        "bed_id": "RESUS-02",
    },
    "pregnancy-001": {
        "mrn": "MRN-2026-0105",
        "full_name": "Grace Mwangi",
        "allergies": "No Known Drug Allergies (NKDA)",
        "triage_priority": "P2 - Very Urgent (Orange)",
        "department": "obs",
        "bed_id": "OBS-05",
    },
    "pediatric-001": {
        "mrn": "MRN-2026-0106",
        "full_name": "Leo Nkurunziza (Child)",
        "allergies": "No Known Drug Allergies (NKDA)",
        "triage_priority": "P2 - Very Urgent (Orange)",
        "department": "peds",
        "bed_id": "PEDS-08",
    },
    "acs-stemi-001": {
        "mrn": "MRN-2026-0107",
        "full_name": "Kwame Mensah",
        "allergies": "No Known Drug Allergies (NKDA)",
        "triage_priority": "P1 - Immediate (Red)",
        "department": "resus",
        "bed_id": "RESUS-04",
    },
    "dka-001": {
        "mrn": "MRN-2026-0108",
        "full_name": "Clara Jensen",
        "allergies": "No Known Drug Allergies (NKDA)",
        "triage_priority": "P1 - Immediate (Red)",
        "department": "medical",
        "bed_id": "MED-12",
    },
    "peds-dehydration-001": {
        "mrn": "MRN-2026-0109",
        "full_name": "Amara Okafor (Infant)",
        "allergies": "No Known Drug Allergies (NKDA)",
        "triage_priority": "P1 - Immediate (Red)",
        "department": "peds",
        "bed_id": "PEDS-09",
    },
    "pph-001": {
        "mrn": "MRN-2026-0110",
        "full_name": "Beatrice Uwase",
        "allergies": "No Known Drug Allergies (NKDA)",
        "triage_priority": "P1 - Immediate (Red)",
        "department": "obs",
        "bed_id": "OBS-06",
    },
    "surgical-abdomen-001": {
        "mrn": "MRN-2026-0111",
        "full_name": "Lukas Becker",
        "allergies": "No Known Drug Allergies (NKDA)",
        "triage_priority": "P2 - Very Urgent (Orange)",
        "department": "surgery",
        "bed_id": "SURG-01",
    },
    "sepsis-urosepsis-001": {
        "mrn": "MRN-2026-0112",
        "full_name": "Margaret O'Connor",
        "allergies": "No Known Drug Allergies (NKDA)",
        "triage_priority": "P1 - Immediate (Red)",
        "department": "medical",
        "bed_id": "MED-13",
    },
}


DEFAULT_OSCE_STATIONS: list[dict[str, Any]] = [
    {
        "station_id": "osce-resus-001",
        "title": "Acute Dyspnoea & Sepsis Resuscitation",
        "specialty": "Emergency Medicine",
        "case_id": "respiratory-severe-001",
        "duration_seconds": 480,
        "warning_bell_seconds": 120,
        "candidate_instructions": (
            "You are a medical registrar called to Emergency Resus Bay 4. A 48-year-old male arrives severely "
            "short of breath with high fever and productive cough. In 8 minutes: (1) Introduce yourself and confirm consent; "
            "(2) Perform systematic ABCDE examination; (3) Order indicated urgent investigations; (4) Initiate acute "
            "stabilization; (5) Deliver structured SBAR handover to Senior Registrar."
        ),
        "clinical_scenario": "Severe community-acquired pneumonia with sepsis and hypoxaemic respiratory failure (NEWS2: 11).",
        "rubric": {
            "max_score": 100,
            "pass_mark": 70,
            "domains": [
                {
                    "domain_id": "communication",
                    "title": "Communication & Professionalism",
                    "max_points": 20,
                    "criteria": [
                        "Introduces self clearly and confirms patient identity",
                        "Addresses acute respiratory distress with empathy and reassurance",
                        "Obtains patient consent before initiating examination",
                        "Speaks calmly in concise phrases without medical jargon",
                    ],
                },
                {
                    "domain_id": "abcde_assessment",
                    "title": "Systematic ABCDE Physical Examination",
                    "max_points": 25,
                    "criteria": [
                        "Assesses airway patency and respiratory effort (accessory muscle use, RR 32/min)",
                        "Auscultates chest bilaterally identifying right lower zone crackles",
                        "Assesses circulation (tachycardia 124 bpm, hypotension 92/58 mmHg, CRT)",
                        "Checks disability/neurological status and core temperature (pyrexia 39.1°C)",
                        "Synthesizes high clinical acuity (NEWS2 >= 7)",
                    ],
                },
                {
                    "domain_id": "diagnostic_justification",
                    "title": "Targeted Investigations & Indication Justification",
                    "max_points": 20,
                    "criteria": [
                        "Orders blood gas (ABG) for hypoxaemia/respiratory failure",
                        "Orders inflammatory/haematology workup (FBC, CRP, Blood Cultures before antibiotics)",
                        "Orders portable Chest X-ray without delaying acute stabilization",
                        "Avoids unindicated or unsafe investigations (e.g. routine CT head in unstable patient)",
                    ],
                },
                {
                    "domain_id": "acute_stabilization",
                    "title": "Acute Resuscitation & Patient Safety",
                    "max_points": 20,
                    "criteria": [
                        "Applies high-flow oxygen immediately to correct SpO2 88%",
                        "Secures large-bore IV access and initiates crystalloid fluid challenge",
                        "Prescribes guideline-directed IV antibiotic therapy promptly",
                        "Checks allergy status and avoids contraindicated medications",
                        "Enforces patient safety and monitoring",
                    ],
                },
                {
                    "domain_id": "sbar_handover",
                    "title": "Structured SBAR Handover & Escalation",
                    "max_points": 15,
                    "criteria": [
                        "States clear Situation (patient, location, acute problem)",
                        "Provides relevant Background (past history, antibiotic timeline)",
                        "Summarizes accurate Assessment (suspected severe CAP, sepsis, NEWS2)",
                        "Gives decisive Recommendation (urgent senior review, HDU/ICU bed request)",
                    ],
                },
            ],
            "critical_fail_triggers": [
                "Sending unstable patient to CT scanner",
                "Prescribing penicillin without checking known allergy",
                "Failing to administer oxygen when SpO2 < 90%",
                "Attempting discharge of physiologically unstable patient",
            ],
        },
    },
    {
        "station_id": "osce-cardio-001",
        "title": "Hyperacute Chest Pain & Anterior STEMI",
        "specialty": "Cardiology / Emergency Medicine",
        "case_id": "acs-stemi-001",
        "duration_seconds": 480,
        "warning_bell_seconds": 120,
        "candidate_instructions": (
            "You are in the Emergency Department. A 58-year-old male presents with 1 hour of crushing retrosternal "
            "chest pain radiating to his left arm with cold diaphoresis. In 8 minutes: (1) Introduce yourself and take "
            "chest pain history; (2) Perform targeted cardiovascular exam; (3) Order immediate 12-lead ECG; "
            "(4) Initiate acute STEMI medical therapy and prepare defibrillator; (5) SBAR handover to Primary PCI team."
        ),
        "clinical_scenario": "Acute anterior ST-elevation myocardial infarction (STEMI) requiring immediate primary PCI activation.",
        "rubric": {
            "max_score": 100,
            "pass_mark": 70,
            "domains": [
                {"domain_id": "communication", "title": "Communication & Professionalism", "max_points": 20, "criteria": ["Introduces self", "Empathic distress management", "Explains cardiac monitoring", "Verifies consent"]},
                {"domain_id": "abcde_assessment", "title": "Systematic ABCDE & Cardiovascular Exam", "max_points": 25, "criteria": ["Assesses pain characteristics (SOCRATES)", "Assesses hemodynamic stability (HR 106, BP 148/92)", "Auscultates heart sounds and bibasal lungs", "Checks peripheral pulses and perfusion"]},
                {"domain_id": "diagnostic_justification", "title": "Targeted Investigations & Indication Justification", "max_points": 20, "criteria": ["Orders urgent 12-lead ECG within 10 minutes", "Recognizes anterior ST elevation (V1-V4)", "Orders baseline troponin without delaying reperfusion", "Orders pre-catheterization renal panel and FBC"]},
                {"domain_id": "acute_stabilization", "title": "Acute STEMI Therapy & Reperfusion Readiness", "max_points": 20, "criteria": ["Administers Aspirin 300 mg chewed STAT", "Ensures continuous cardiac monitoring and defibrillator on standby", "Titrates analgesia / sublingual nitrates appropriately", "Respects contraindications"]},
                {"domain_id": "sbar_handover", "title": "Structured SBAR Handover & Cath Lab Escalation", "max_points": 15, "criteria": ["Clear Situation (anterior STEMI)", "Concise Background (cardiovascular risks)", "Accurate Assessment (ongoing ischaemia)", "Actionable Recommendation (immediate Primary PCI team activation)"]},
            ],
            "critical_fail_triggers": [
                "Delaying 12-lead ECG or catheterization lab transfer to wait for troponin lab result",
                "Failing to prescribe or administer antiplatelet loading (Aspirin)",
                "Discharging or ignoring acute ischemic symptoms",
            ],
        },
    },
    {
        "station_id": "osce-obs-001",
        "title": "Primary Postpartum Haemorrhage & Maternal Shock",
        "specialty": "Obstetrics & Gynaecology",
        "case_id": "pph-001",
        "duration_seconds": 480,
        "warning_bell_seconds": 120,
        "candidate_instructions": (
            "You are called to Labour Ward Bed 5. A 31-year-old woman is bleeding heavily 45 minutes after spontaneous "
            "delivery of a 4.1 kg infant. She is dizzy, pale and tachycardic. In 8 minutes: (1) Call for urgent multidisciplinary "
            "help; (2) Perform 4T examination (Tone, Trauma, Tissue, Thrombin); (3) Order emergency crossmatch and clotting; "
            "(4) Initiate medical uterotonics, Tranexamic Acid and fluid resuscitation; (5) Deliver SBAR to Senior Obstetrician."
        ),
        "clinical_scenario": "Major primary postpartum haemorrhage secondary to uterine atony with haemorrhagic shock (Shock Index > 1.5).",
        "rubric": {
            "max_score": 100,
            "pass_mark": 70,
            "domains": [
                {"domain_id": "communication", "title": "Communication & Team Calling", "max_points": 20, "criteria": ["Introduces self and reassures mother", "Calls emergency obstetric and anaesthetic help immediately", "Maintains clear closed-loop communication with midwife"]},
                {"domain_id": "abcde_assessment", "title": "Systematic ABCDE & 4T Obstetric Exam", "max_points": 25, "criteria": ["Identifies maternal shock (BP 84/52, HR 128 bpm)", "Palpates abdomen identifying soft, boggy, uncontracted uterine fundus (Tone)", "Performs immediate bimanual uterine massage", "Inspects for genital tract tears (Trauma) and checks placenta (Tissue)"]},
                {"domain_id": "diagnostic_justification", "title": "Targeted Investigations & Blood Bank Orders", "max_points": 20, "criteria": ["Orders emergency Group, Screen & Crossmatch (4 units PRBC)", "Orders coagulation screen and fibrinogen", "Orders urgent blood gas to assess lactate and shock depth"]},
                {"domain_id": "acute_stabilization", "title": "Resuscitation & Protocolized Hemostatic Therapy", "max_points": 20, "criteria": ["Inserts two large-bore 14G/16G IV cannulae and starts warmed fluids", "Administers first-line uterotonic (IV Oxytocin STAT)", "Administers IV Tranexamic Acid 1 g within 3 hours", "Catheterizes bladder to decompress uterus"]},
                {"domain_id": "sbar_handover", "title": "Structured SBAR Handover & Surgical Escalation", "max_points": 15, "criteria": ["Concise Situation (Major PPH with shock)", "Accurate Background (G4P4, macrosomic infant)", "Assessment (Uterine atony responding suboptimally)", "Decisive Recommendation (Senior review in theatre / balloon tamponade)"]},
            ],
            "critical_fail_triggers": [
                "Failing to perform bimanual uterine massage and administer Oxytocin STAT",
                "Delaying fluid/blood resuscitation and Tranexamic Acid in haemorrhagic shock",
                "Failing to call for urgent senior obstetric assistance",
            ],
        },
    },
    {
        "station_id": "osce-peds-001",
        "title": "Pediatric Severe Dehydration & Shock (WHO Plan C)",
        "specialty": "Pediatrics / Emergency Medicine",
        "case_id": "peds-dehydration-001",
        "duration_seconds": 480,
        "warning_bell_seconds": 120,
        "candidate_instructions": (
            "You are in Pediatric Triage. A 14-month-old infant (weight 9.5 kg) is brought in with 2 days of profuse watery "
            "diarrhoea and vomiting. The child is lethargic, with sunken eyes and prolonged skin pinch. In 8 minutes: "
            "(1) Formulate clinical triage and communicate with caregiver; (2) Check for WHO danger signs; "
            "(3) Check immediate bedside glucose; (4) Initiate WHO Plan C IV fluid resuscitation; (5) SBAR handover."
        ),
        "clinical_scenario": "Severe dehydration and hypovolaemic shock complicating rotavirus gastroenteritis with hypoglycaemia (2.9 mmol/L).",
        "rubric": {
            "max_score": 100,
            "pass_mark": 70,
            "domains": [
                {"domain_id": "communication", "title": "Communication with Caregiver & Empathy", "max_points": 20, "criteria": ["Greets caregiver warmly and acknowledges distress", "Explains urgent assessment steps calmly", "Obtains weight and vaccination/intake history"]},
                {"domain_id": "abcde_assessment", "title": "Systematic Pediatric ABCDE & Danger Signs", "max_points": 25, "criteria": ["Assesses consciousness (lethargic, unable to drink)", "Assesses hydration (sunken eyes, skin pinch > 2s)", "Checks capillary refill time (> 3s) and rapid weak pulse (162 bpm)", "Excludes bipedal oedema and severe malnutrition"]},
                {"domain_id": "diagnostic_justification", "title": "Targeted Investigations & Bedside Testing", "max_points": 20, "criteria": ["Checks point-of-care blood glucose immediately (detects 2.9 mmol/L)", "Orders renal function and electrolytes", "Orders stool rotavirus/antigen without delaying resuscitation", "Avoids unnecessary radiation (cranial CT)"]},
                {"domain_id": "acute_stabilization", "title": "Resuscitation: WHO Plan C & Hypoglycaemia Bolus", "max_points": 20, "criteria": ["Corrects hypoglycaemia with IV 10% Dextrose (2-5 mL/kg STAT)", "Initiates WHO Plan C IV Ringer Lactate / Normal Saline infusion (30 mL/kg over 1 hr)", "Avoids oral-only fluids in a floppy lethargic infant", "Avoids anti-motility drugs or inappropriate antibiotics"]},
                {"domain_id": "sbar_handover", "title": "Structured SBAR Handover & Pediatric HDU Escalation", "max_points": 15, "criteria": ["Concise Situation (infant with severe dehydration and shock)", "Background (acute gastroenteritis, intake)", "Assessment (Plan C initiated, glucose corrected)", "Recommendation (Admit to Pediatric HDU for ongoing fluid deficit titration)"]},
            ],
            "critical_fail_triggers": [
                "Failing to check and correct pediatric hypoglycaemia (< 3.0 mmol/L)",
                "Using oral rehydration alone in a floppy, lethargic infant in shock (requires IV Plan C)",
                "Prescribing anti-motility drugs (loperamide) in pediatric acute diarrhea",
            ],
        },
    },
    {
        "station_id": "osce-trauma-001",
        "title": "Blunt Polytrauma & Haemorrhagic Shock",
        "specialty": "Trauma & Surgery",
        "case_id": "trauma-001",
        "duration_seconds": 480,
        "warning_bell_seconds": 120,
        "candidate_instructions": (
            "You are the Trauma Team Leader in the Resuscitation Bay. A 27-year-old woman arrives following a high-velocity "
            "motorcycle collision. She has severe chest pain, left thigh deformity, and hypotension (BP 88/56 mmHg, HR 122 bpm). "
            "In 8 minutes: (1) Maintain cervical spine precautions; (2) Perform Primary Survey (ATLS ABCDE); "
            "(3) Order bedside eFAST and blood products; (4) Initiate balanced resuscitation; (5) SBAR handover to Trauma Surgeon."
        ),
        "clinical_scenario": "High-velocity blunt polytrauma with blunt thoracic trauma, pelvic/thigh injury and occult intra-abdominal bleeding in shock.",
        "rubric": {
            "max_score": 100,
            "pass_mark": 70,
            "domains": [
                {"domain_id": "communication", "title": "Trauma Team Leadership & Communication", "max_points": 20, "criteria": ["Clear delegation to nursing and airway staff", "Communicates calmly with conscious trauma patient", "Enforces cervical spine immobilization"]},
                {"domain_id": "abcde_assessment", "title": "ATLS Primary Survey (ABCDE)", "max_points": 25, "criteria": ["A: Airway with inline cervical spine stabilization", "B: Chest auscultation and inspection for tension pneumothorax", "C: Palpation of central/peripheral pulses, CRT, BP 88/56, pelvic stability check", "D: GCS score and pupillary reflexes", "E: Exposure and active hypothermia prevention"]},
                {"domain_id": "diagnostic_justification", "title": "Bedside Ultrasound (eFAST) & Laboratory Orders", "max_points": 20, "criteria": ["Performs or orders bedside eFAST (detects free fluid)", "Orders urgent portable chest/pelvis X-rays", "Sends emergency Group & Crossmatch with FBC and coagulation", "Avoids transferring unstable patient to CT suite before stabilization"]},
                {"domain_id": "acute_stabilization", "title": "Balanced Resuscitation & Hemorrhage Control", "max_points": 20, "criteria": ["Applies high-flow 15 L/min oxygen via non-rebreather", "Secures two large-bore IV access points", "Applies pelvic binder / SAM splint if pelvic fracture suspected", "Initiates balanced blood resuscitation / Tranexamic Acid", "Prevents lethal triad (hypothermia, acidosis, coagulopathy)"]},
                {"domain_id": "sbar_handover", "title": "Structured SBAR Handover & Emergency Theatre Escalation", "max_points": 15, "criteria": ["Situation (Polytrauma with positive eFAST and class III shock)", "Background (Motorcycle crash, helmet worn)", "Assessment (Occult intra-abdominal hemorrhage)", "Recommendation (Immediate emergency laparotomy in theatre)"]},
            ],
            "critical_fail_triggers": [
                "Sending an unstable trauma patient to the CT scanner before hemodynamic resuscitation",
                "Missing life-threatening tension pneumothorax or airway obstruction",
                "Failing to activate the Major Trauma / Massive Transfusion protocol",
            ],
        },
    },
    {
        "station_id": "osce-sepsis-001",
        "title": "Severe Urosepsis & Septic Shock (Sepsis Six)",
        "specialty": "Internal Medicine / Infectious Diseases",
        "case_id": "sepsis-urosepsis-001",
        "duration_seconds": 480,
        "warning_bell_seconds": 120,
        "candidate_instructions": (
            "You are on Acute Medical Take. A 68-year-old woman is brought in with violent rigors, left flank pain, and acute "
            "confusion. Vitals: Temp 39.4°C, HR 126 bpm, BP 86/50 mmHg, RR 28/min, SpO2 92%. In 8 minutes: "
            "(1) Introduce yourself and assess confusion; (2) Perform ABCDE examination; (3) Implement the complete Sepsis Six pathway; "
            "(4) Prescribe and administer emergency therapy; (5) Deliver SBAR to Medical Registrar."
        ),
        "clinical_scenario": "Severe urosepsis from acute pyelonephritis with septic shock, lactic acidosis (4.5 mmol/L) and AKI.",
        "rubric": {
            "max_score": 100,
            "pass_mark": 70,
            "domains": [
                {"domain_id": "communication", "title": "Communication with Confused Patient & Relative", "max_points": 20, "criteria": ["Introduces self clearly with reassuring tone", "Identifies acute confusion / delirium", "Maintains respectful patient dignity"]},
                {"domain_id": "abcde_assessment", "title": "Systematic ABCDE & Flank Examination", "max_points": 25, "criteria": ["Assesses tachypnoea (28/min) and hypoxaemia (SpO2 92%)", "Identifies septic shock (BP 86/50, HR 126 bpm, CRT 3.5s)", "Palpates abdomen demonstrating left renal angle tenderness", "Calculates high NEWS2 score (>= 10)"]},
                {"domain_id": "diagnostic_justification", "title": "Targeted Investigations & Sepsis Workup", "max_points": 20, "criteria": ["Orders blood cultures (2 sets) before antibiotics", "Orders blood gas measuring serum lactate (4.5 mmol/L)", "Orders urinalysis and urine microscopy/culture", "Orders full blood count and renal function (detects AKI)"]},
                {"domain_id": "acute_stabilization", "title": "Sepsis Six Pathway Implementation", "max_points": 20, "criteria": ["Delivers oxygen to maintain SpO2 >= 94%", "Initiates IV 30 mL/kg crystalloid fluid resuscitation bolus", "Administers broad-spectrum IV antimicrobials within 1 hour", "Catheterizes patient for strict hourly urine output monitoring", "Avoids contraindicated nephrotoxic drugs (NSAIDs) in AKI"]},
                {"domain_id": "sbar_handover", "title": "Structured SBAR Handover & Medical HDU Escalation", "max_points": 15, "criteria": ["Situation (Septic shock secondary to acute pyelonephritis)", "Background (Recurrent UTI history, previous medications)", "Assessment (Lactate 4.5, refractory hypotension needing vasopressors)", "Recommendation (Urgent admission to Medical HDU / ICU for central line and noradrenaline)"]},
            ],
            "critical_fail_triggers": [
                "Failing to prescribe or administer IV antibiotics within 1 hour in septic shock",
                "Withholding fluid resuscitation in hypotensive septic shock",
                "Prescribing nephrotoxic NSAIDs to a patient with acute septic renal impairment",
                "Discharging or failing to escalate a patient with septic shock",
            ],
        },
    },
]


_HOSPITAL_SCHEMA_INITIALIZED: set[str] = set()
_DEFAULT_CASES_CACHE: dict[str, dict[str, Any]] = {}


def _table_columns(db: sqlite3.Connection, table_name: str) -> dict[str, dict[str, Any]]:
    rows = db.execute(f"PRAGMA table_info({table_name})").fetchall()
    return {
        row[1]: {"type": row[2], "notnull": bool(row[3]), "pk": int(row[5])}
        for row in rows
    }


def _has_strict_tenant_pk(db: sqlite3.Connection, table_name: str) -> bool:
    cols = _table_columns(db, table_name)
    inst = cols.get("institution_id")
    if not inst:
        return False
    return bool(inst["notnull"]) and inst["pk"] > 0


def _table_exists(db: sqlite3.Connection, table_name: str) -> bool:
    return bool(
        db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
            (table_name,),
        ).fetchone()
    )


def _sync_demo_fixtures(db: sqlite3.Connection, cases_dict: dict[str, dict[str, Any]], now: str) -> None:
    """Persist read-only demonstration templates separately from institution-owned clinical records."""
    for bed_id, dept_id, dept_name, label, default_case_id in DEFAULT_BEDS:
        payload = {
            "bed_id": bed_id,
            "department_id": dept_id,
            "department_name": dept_name,
            "label": label,
            "default_case_id": default_case_id,
        }
        db.execute(
            """INSERT OR REPLACE INTO hospital_demo_fixtures(fixture_type, fixture_key, payload_json, created_at)
               VALUES('bed', ?, ?, ?)""",
            (bed_id, json.dumps(payload, sort_keys=True), now),
        )
    for cid, case in cases_dict.items():
        prof = DEFAULT_PATIENT_PROFILES.get(cid, {})
        payload = {
            "case_id": cid,
            "patient_id": f"pt-{cid}",
            "mrn": prof.get("mrn", f"MRN-2026-{abs(hash(cid)) % 9000 + 1000}"),
            "full_name": prof.get("full_name", case.get("patient_name", f"Patient ({case['title']})")),
            "age": str(case.get("age", 40)),
            "sex": str(case.get("sex", "adult")),
            "phenotype": str(case.get("phenotype", "black-male")),
            "allergies": prof.get("allergies", "NKDA"),
            "chief_complaint": str(case.get("opening", case.get("title", ""))),
            "triage_priority": prof.get("triage_priority", "P2 - Very Urgent (Orange)"),
            "department": prof.get("department", "resus"),
            "bed_id": prof.get("bed_id"),
        }
        db.execute(
            """INSERT OR REPLACE INTO hospital_demo_fixtures(fixture_type, fixture_key, payload_json, created_at)
               VALUES('patient', ?, ?, ?)""",
            (cid, json.dumps(payload, sort_keys=True), now),
        )


def seed_institution_hospital_records(
    db: sqlite3.Connection,
    institution_id: str,
    cases_dict: dict[str, dict[str, Any]] | None = None,
) -> dict[str, int]:
    """Create isolated, institution-owned starter beds and synthetic patients for one tenant."""
    inst_id = (institution_id or "").strip()
    if not inst_id:
        raise ValueError("Explicit institution_id is required to seed hospital records.")
    if _table_exists(db, "institutions"):
        exists = db.execute(
            "SELECT 1 FROM institutions WHERE institution_id=?",
            (inst_id,),
        ).fetchone()
        if not exists:
            return {"beds_seeded": 0, "patients_seeded": 0}

    now = utc_now()
    active_cases = cases_dict if cases_dict else _DEFAULT_CASES_CACHE
    beds_seeded = 0
    patients_seeded = 0

    existing_bed = db.execute(
        "SELECT 1 FROM hospital_beds WHERE institution_id=? LIMIT 1",
        (inst_id,),
    ).fetchone()
    if not existing_bed:
        for bed_id, dept_id, dept_name, label, default_case_id in DEFAULT_BEDS:
            status = "occupied" if default_case_id else "available"
            patient_id = f"pt-{default_case_id}" if default_case_id else None
            cur = db.execute(
                """INSERT OR IGNORE INTO hospital_beds(
                     bed_id,institution_id,department_id,department_name,label,status,patient_id,case_id,updated_at
                   ) VALUES(?,?,?,?,?,?,?,?,?)""",
                (bed_id, inst_id, dept_id, dept_name, label, status, patient_id, default_case_id, now),
            )
            beds_seeded += cur.rowcount

    if active_cases:
        for cid, case in active_cases.items():
            prof = DEFAULT_PATIENT_PROFILES.get(cid, {})
            patient_id = f"pt-{cid}"
            mrn = prof.get("mrn", f"MRN-2026-{abs(hash(cid)) % 9000 + 1000}")
            full_name = prof.get("full_name", case.get("patient_name", f"Patient ({case['title']})"))
            allergies = prof.get("allergies", "NKDA")
            priority = prof.get("triage_priority", "P2 - Very Urgent (Orange)")
            dept = prof.get("department", "resus")
            bed_id = prof.get("bed_id")
            cur = db.execute(
                """INSERT OR IGNORE INTO hospital_patients(
                     patient_id,institution_id,mrn,full_name,age,sex,phenotype,allergies,case_id,
                     chief_complaint,triage_priority,current_department,assigned_bed_id,
                     registration_status,created_at,updated_at
                   ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    patient_id,
                    inst_id,
                    mrn,
                    full_name,
                    str(case.get("age", 40)),
                    str(case.get("sex", "adult")),
                    str(case.get("phenotype", "black-male")),
                    allergies,
                    cid,
                    str(case.get("opening", case.get("title", ""))),
                    priority,
                    dept,
                    bed_id,
                    "triaged" if bed_id else "awaiting_triage",
                    now,
                    now,
                ),
            )
            patients_seeded += cur.rowcount

    return {"beds_seeded": beds_seeded, "patients_seeded": patients_seeded}


def ensure_institution_hospital_seeded(
    db: sqlite3.Connection,
    institution_id: str | None,
    cases_dict: dict[str, dict[str, Any]] | None = None,
) -> None:
    """Ensure a valid institution has its own isolated hospital beds and starter patients."""
    inst_id = (institution_id or "").strip()
    if not inst_id:
        return
    if not _table_exists(db, "hospital_beds") or not _table_exists(db, "hospital_patients"):
        return
    has_beds = db.execute("SELECT 1 FROM hospital_beds WHERE institution_id=? LIMIT 1", (inst_id,)).fetchone()
    has_patients = db.execute("SELECT 1 FROM hospital_patients WHERE institution_id=? LIMIT 1", (inst_id,)).fetchone()
    if not has_beds or (not has_patients and (cases_dict or _DEFAULT_CASES_CACHE)):
        seed_institution_hospital_records(db, inst_id, cases_dict=cases_dict)


def migrate_hospital_tenant_isolation(
    db: sqlite3.Connection,
    cases_dict: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Reversible migration enforcing explicit non-null tenant ownership on hospital tables.

    - Quarantines legacy NULL-tenant rows from hospital_beds / hospital_patients into
      hospital_legacy_unassigned_quarantine (preserving full rollback capability).
    - Rebuilds hospital_beds and hospital_patients with composite (institution_id, ...) PKs
      and NOT NULL foreign keys to institutions(institution_id).
    - Adds and backfills institution_id across triage_records, clinical_notes, prescriptions,
      clinical_handovers, investigation_orders, and osce_evaluations.
    """
    now = utc_now()
    db.execute(
        """CREATE TABLE IF NOT EXISTS hospital_legacy_unassigned_quarantine (
             quarantine_id INTEGER PRIMARY KEY AUTOINCREMENT,
             source_table TEXT NOT NULL,
             original_id TEXT NOT NULL,
             payload_json TEXT NOT NULL,
             migrated_at TEXT NOT NULL
           )"""
    )
    quarantined_beds = 0
    quarantined_patients = 0
    migrated_beds = 0
    migrated_patients = 0
    valid_insts: set[str] = set()
    if _table_exists(db, "institutions"):
        valid_insts = {str(r[0]) for r in db.execute("SELECT institution_id FROM institutions").fetchall()}

    fk_was_on = int(db.execute("PRAGMA foreign_keys").fetchone()[0])

    # 1. Migrate legacy hospital_beds -> composite PK (institution_id, bed_id) NOT NULL
    if _table_exists(db, "hospital_beds") and not _has_strict_tenant_pk(db, "hospital_beds"):
        cols = _table_columns(db, "hospital_beds")
        has_inst_col = "institution_id" in cols
        if has_inst_col:
            rows = db.execute("SELECT * FROM hospital_beds").fetchall()
        else:
            rows = db.execute("SELECT *, NULL AS institution_id FROM hospital_beds").fetchall()
        col_names = [d[0] for d in db.execute("SELECT * FROM hospital_beds LIMIT 0").description]

        try:
            db.commit()
            db.execute("PRAGMA foreign_keys=OFF")
            db.execute("ALTER TABLE hospital_beds RENAME TO _legacy_hospital_beds_wp06")
            db.execute(
                """CREATE TABLE hospital_beds (
                     bed_id TEXT NOT NULL,
                     institution_id TEXT NOT NULL REFERENCES institutions(institution_id) ON DELETE CASCADE,
                     department_id TEXT NOT NULL,
                     department_name TEXT NOT NULL,
                     label TEXT NOT NULL,
                     status TEXT NOT NULL DEFAULT 'available' CHECK(status IN ('available','occupied','cleaning','reserved')),
                     patient_id TEXT,
                     session_id INTEGER,
                     case_id TEXT,
                     updated_at TEXT NOT NULL,
                     PRIMARY KEY (institution_id, bed_id)
                   )"""
            )
            for raw in rows:
                d = {col_names[i]: raw[i] for i in range(len(col_names))}
                inst_val = (d.get("institution_id") or "").strip() if has_inst_col else ""
                if inst_val and (not valid_insts or inst_val in valid_insts):
                    db.execute(
                        """INSERT OR IGNORE INTO hospital_beds(
                             bed_id,institution_id,department_id,department_name,label,status,patient_id,session_id,case_id,updated_at
                           ) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                        (
                            d["bed_id"], inst_val, d["department_id"], d["department_name"],
                            d["label"], d["status"], d.get("patient_id"), d.get("session_id"),
                            d.get("case_id"), d.get("updated_at") or now,
                        ),
                    )
                    migrated_beds += 1
                else:
                    db.execute(
                        """INSERT INTO hospital_legacy_unassigned_quarantine(source_table, original_id, payload_json, migrated_at)
                           VALUES('hospital_beds', ?, ?, ?)""",
                        (str(d["bed_id"]), json.dumps(d, sort_keys=True), now),
                    )
                    quarantined_beds += 1
            db.execute("DROP TABLE _legacy_hospital_beds_wp06")
            db.commit()
        finally:
            if fk_was_on:
                db.execute("PRAGMA foreign_keys=ON")

    # 2. Migrate legacy hospital_patients -> composite PK (institution_id, patient_id) NOT NULL + UNIQUE(institution_id, mrn)
    if _table_exists(db, "hospital_patients") and not _has_strict_tenant_pk(db, "hospital_patients"):
        cols = _table_columns(db, "hospital_patients")
        has_inst_col = "institution_id" in cols
        rows = db.execute("SELECT * FROM hospital_patients").fetchall()
        col_names = [d[0] for d in db.execute("SELECT * FROM hospital_patients LIMIT 0").description]

        try:
            db.commit()
            db.execute("PRAGMA foreign_keys=OFF")
            db.execute("ALTER TABLE hospital_patients RENAME TO _legacy_hospital_patients_wp06")
            db.execute(
                """CREATE TABLE hospital_patients (
                     patient_id TEXT NOT NULL,
                     institution_id TEXT NOT NULL REFERENCES institutions(institution_id) ON DELETE CASCADE,
                     mrn TEXT NOT NULL,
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
                     created_at TEXT NOT NULL,
                     updated_at TEXT NOT NULL,
                     PRIMARY KEY (institution_id, patient_id),
                     UNIQUE (institution_id, mrn)
                   )"""
            )
            for raw in rows:
                d = {col_names[i]: raw[i] for i in range(len(col_names))}
                inst_val = (d.get("institution_id") or "").strip() if has_inst_col else ""
                if inst_val and (not valid_insts or inst_val in valid_insts):
                    db.execute(
                        """INSERT OR IGNORE INTO hospital_patients(
                             patient_id,institution_id,mrn,full_name,age,sex,phenotype,allergies,case_id,
                             chief_complaint,triage_priority,current_department,assigned_bed_id,
                             registration_status,created_at,updated_at
                           ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (
                            d["patient_id"], inst_val, d["mrn"], d["full_name"], str(d["age"]),
                            d["sex"], d.get("phenotype", "black-male"), d.get("allergies", "NKDA"),
                            d["case_id"], d["chief_complaint"], d.get("triage_priority", "P2 - Very Urgent (Orange)"),
                            d.get("current_department", "resus"), d.get("assigned_bed_id"),
                            d.get("registration_status", "registered"), d.get("created_at") or now,
                            d.get("updated_at") or now,
                        ),
                    )
                    migrated_patients += 1
                else:
                    db.execute(
                        """INSERT INTO hospital_legacy_unassigned_quarantine(source_table, original_id, payload_json, migrated_at)
                           VALUES('hospital_patients', ?, ?, ?)""",
                        (str(d["patient_id"]), json.dumps(d, sort_keys=True), now),
                    )
                    quarantined_patients += 1
            db.execute("DROP TABLE _legacy_hospital_patients_wp06")
            db.commit()
        finally:
            if fk_was_on:
                db.execute("PRAGMA foreign_keys=ON")

    # 3. Ensure institution_id exists and is backfilled across all session-linked workflow tables
    for tbl in (
        "triage_records",
        "clinical_notes",
        "prescriptions",
        "clinical_handovers",
        "investigation_orders",
        "osce_evaluations",
    ):
        if not _table_exists(db, tbl):
            continue
        cols = _table_columns(db, tbl)
        if "institution_id" not in cols:
            db.execute(f"ALTER TABLE {tbl} ADD COLUMN institution_id TEXT REFERENCES institutions(institution_id)")
        if _table_exists(db, "sessions") and "session_id" in cols:
            db.execute(
                f"""UPDATE {tbl}
                    SET institution_id = (
                        SELECT s.institution_id FROM sessions s WHERE s.id = {tbl}.session_id
                    )
                    WHERE institution_id IS NULL"""
            )

    db.execute("CREATE INDEX IF NOT EXISTS idx_hospital_beds_inst_dept ON hospital_beds(institution_id, department_id, status)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_hospital_patients_inst_case ON hospital_patients(institution_id, case_id)")
    if _table_exists(db, "triage_records"):
        db.execute("CREATE INDEX IF NOT EXISTS idx_triage_records_inst ON triage_records(institution_id, session_id)")
    if _table_exists(db, "clinical_notes"):
        db.execute("CREATE INDEX IF NOT EXISTS idx_clinical_notes_inst ON clinical_notes(institution_id, session_id)")

    seeded_institutions = 0
    if valid_insts:
        for inst_id in sorted(valid_insts):
            res = seed_institution_hospital_records(db, inst_id, cases_dict=cases_dict)
            if res["beds_seeded"] or res["patients_seeded"]:
                seeded_institutions += 1

    return {
        "migrated_beds": migrated_beds,
        "migrated_patients": migrated_patients,
        "quarantined_beds": quarantined_beds,
        "quarantined_patients": quarantined_patients,
        "seeded_institutions": seeded_institutions,
    }


def rollback_hospital_tenant_isolation(db: sqlite3.Connection) -> dict[str, Any]:
    """Rollback procedure restoring legacy nullable-tenant tables and archived quarantine rows."""
    restored_beds = 0
    restored_patients = 0
    fk_was_on = int(db.execute("PRAGMA foreign_keys").fetchone()[0])

    try:
        db.commit()
        db.execute("PRAGMA foreign_keys=OFF")

        if _table_exists(db, "hospital_beds") and _has_strict_tenant_pk(db, "hospital_beds"):
            existing = db.execute("SELECT * FROM hospital_beds").fetchall()
            col_names = [d[0] for d in db.execute("SELECT * FROM hospital_beds LIMIT 0").description]
            db.execute("ALTER TABLE hospital_beds RENAME TO _strict_hospital_beds_wp06")
            db.execute(
                """CREATE TABLE hospital_beds (
                     bed_id TEXT PRIMARY KEY,
                     department_id TEXT NOT NULL,
                     department_name TEXT NOT NULL,
                     label TEXT NOT NULL,
                     status TEXT NOT NULL DEFAULT 'available' CHECK(status IN ('available','occupied','cleaning','reserved')),
                     patient_id TEXT,
                     session_id INTEGER,
                     case_id TEXT,
                     updated_at TEXT NOT NULL,
                     institution_id TEXT
                   )"""
            )
            for raw in existing:
                d = {col_names[i]: raw[i] for i in range(len(col_names))}
                db.execute(
                    """INSERT OR IGNORE INTO hospital_beds(
                         bed_id,department_id,department_name,label,status,patient_id,session_id,case_id,updated_at,institution_id
                       ) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                    (
                        d["bed_id"], d["department_id"], d["department_name"], d["label"],
                        d["status"], d.get("patient_id"), d.get("session_id"), d.get("case_id"),
                        d["updated_at"], d.get("institution_id"),
                    ),
                )
            if _table_exists(db, "hospital_legacy_unassigned_quarantine"):
                q_rows = db.execute(
                    "SELECT payload_json FROM hospital_legacy_unassigned_quarantine WHERE source_table='hospital_beds'"
                ).fetchall()
                for q in q_rows:
                    d = json.loads(q[0])
                    cur = db.execute(
                        """INSERT OR REPLACE INTO hospital_beds(
                             bed_id,department_id,department_name,label,status,patient_id,session_id,case_id,updated_at,institution_id
                           ) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                        (
                            d["bed_id"], d["department_id"], d["department_name"], d["label"],
                            d["status"], d.get("patient_id"), d.get("session_id"), d.get("case_id"),
                            d.get("updated_at") or utc_now(), d.get("institution_id"),
                        ),
                    )
                    restored_beds += cur.rowcount
            db.execute("DROP TABLE _strict_hospital_beds_wp06")

        if _table_exists(db, "hospital_patients") and _has_strict_tenant_pk(db, "hospital_patients"):
            existing = db.execute("SELECT * FROM hospital_patients").fetchall()
            col_names = [d[0] for d in db.execute("SELECT * FROM hospital_patients LIMIT 0").description]
            db.execute("ALTER TABLE hospital_patients RENAME TO _strict_hospital_patients_wp06")
            db.execute(
                """CREATE TABLE hospital_patients (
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
                   )"""
            )
            for raw in existing:
                d = {col_names[i]: raw[i] for i in range(len(col_names))}
                db.execute(
                    """INSERT OR IGNORE INTO hospital_patients(
                         patient_id,mrn,full_name,age,sex,phenotype,allergies,case_id,
                         chief_complaint,triage_priority,current_department,assigned_bed_id,
                         registration_status,institution_id,created_at,updated_at
                       ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        d["patient_id"], d["mrn"], d["full_name"], str(d["age"]), d["sex"],
                        d.get("phenotype", "black-male"), d.get("allergies", "NKDA"), d["case_id"],
                        d["chief_complaint"], d.get("triage_priority", "P2 - Very Urgent (Orange)"),
                        d.get("current_department", "resus"), d.get("assigned_bed_id"),
                        d.get("registration_status", "registered"), d.get("institution_id"),
                        d["created_at"], d["updated_at"],
                    ),
                )
            if _table_exists(db, "hospital_legacy_unassigned_quarantine"):
                q_rows = db.execute(
                    "SELECT payload_json FROM hospital_legacy_unassigned_quarantine WHERE source_table='hospital_patients'"
                ).fetchall()
                for q in q_rows:
                    d = json.loads(q[0])
                    cur = db.execute(
                        """INSERT OR REPLACE INTO hospital_patients(
                             patient_id,mrn,full_name,age,sex,phenotype,allergies,case_id,
                             chief_complaint,triage_priority,current_department,assigned_bed_id,
                             registration_status,institution_id,created_at,updated_at
                           ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (
                            d["patient_id"], d["mrn"], d["full_name"], str(d["age"]), d["sex"],
                            d.get("phenotype", "black-male"), d.get("allergies", "NKDA"), d["case_id"],
                            d["chief_complaint"], d.get("triage_priority", "P2 - Very Urgent (Orange)"),
                            d.get("current_department", "resus"), d.get("assigned_bed_id"),
                            d.get("registration_status", "registered"), d.get("institution_id"),
                            d.get("created_at") or utc_now(), d.get("updated_at") or utc_now(),
                        ),
                    )
                    restored_patients += cur.rowcount
            db.execute("DROP TABLE _strict_hospital_patients_wp06")
        db.commit()
    finally:
        if fk_was_on:
            db.execute("PRAGMA foreign_keys=ON")

    _HOSPITAL_SCHEMA_INITIALIZED.clear()
    return {"restored_beds": restored_beds, "restored_patients": restored_patients}


def init_hospital_schema(db: sqlite3.Connection, cases_dict: dict[str, dict[str, Any]]) -> None:
    """Create and migrate tenant-isolated hospital workflow tables idempotently (WP-06)."""
    global _HOSPITAL_SCHEMA_INITIALIZED, _DEFAULT_CASES_CACHE
    if cases_dict:
        _DEFAULT_CASES_CACHE = dict(cases_dict)
    db_file = ""
    try:
        db_file = str(db.execute("PRAGMA database_list").fetchone()[2] or "")
    except Exception:
        db_file = ""
    has_patients = _table_exists(db, "hospital_patients")
    has_beds = _table_exists(db, "hospital_beds")
    has_osce = _table_exists(db, "osce_stations")
    has_strict_tables = (
        has_patients
        and has_beds
        and _has_strict_tenant_pk(db, "hospital_patients")
        and _has_strict_tenant_pk(db, "hospital_beds")
    )
    has_ev_inst = (
        has_osce
        and "institution_id" in _table_columns(db, "osce_evaluations")
        and "institution_id" in _table_columns(db, "triage_records")
        and "institution_id" in _table_columns(db, "clinical_notes")
    )
    if has_strict_tables and has_ev_inst and db_file and db_file in _HOSPITAL_SCHEMA_INITIALIZED:
        return

    db.executescript("""
    CREATE TABLE IF NOT EXISTS hospital_demo_fixtures (
      fixture_type TEXT NOT NULL,
      fixture_key TEXT NOT NULL,
      payload_json TEXT NOT NULL,
      created_at TEXT NOT NULL,
      PRIMARY KEY (fixture_type, fixture_key)
    );
    CREATE TABLE IF NOT EXISTS hospital_legacy_unassigned_quarantine (
      quarantine_id INTEGER PRIMARY KEY AUTOINCREMENT,
      source_table TEXT NOT NULL,
      original_id TEXT NOT NULL,
      payload_json TEXT NOT NULL,
      migrated_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS hospital_patients (
      patient_id TEXT NOT NULL,
      institution_id TEXT NOT NULL REFERENCES institutions(institution_id) ON DELETE CASCADE,
      mrn TEXT NOT NULL,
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
      created_at TEXT NOT NULL,
      updated_at TEXT NOT NULL,
      PRIMARY KEY (institution_id, patient_id),
      UNIQUE (institution_id, mrn)
    );
    CREATE TABLE IF NOT EXISTS hospital_beds (
      bed_id TEXT NOT NULL,
      institution_id TEXT NOT NULL REFERENCES institutions(institution_id) ON DELETE CASCADE,
      department_id TEXT NOT NULL,
      department_name TEXT NOT NULL,
      label TEXT NOT NULL,
      status TEXT NOT NULL DEFAULT 'available' CHECK(status IN ('available','occupied','cleaning','reserved')),
      patient_id TEXT,
      session_id INTEGER,
      case_id TEXT,
      updated_at TEXT NOT NULL,
      PRIMARY KEY (institution_id, bed_id)
    );
    CREATE TABLE IF NOT EXISTS triage_records (
      triage_id TEXT PRIMARY KEY,
      session_id INTEGER NOT NULL,
      institution_id TEXT REFERENCES institutions(institution_id),
      case_id TEXT NOT NULL,
      priority_level TEXT NOT NULL,
      news2_score INTEGER NOT NULL,
      chief_complaint TEXT NOT NULL,
      nursing_note TEXT NOT NULL,
      triaged_by TEXT NOT NULL,
      created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS prescriptions (
      prescription_id TEXT PRIMARY KEY,
      session_id INTEGER NOT NULL,
      institution_id TEXT REFERENCES institutions(institution_id),
      case_id TEXT NOT NULL,
      med_id TEXT NOT NULL,
      medication_name TEXT NOT NULL,
      dose TEXT NOT NULL,
      route TEXT NOT NULL,
      frequency TEXT NOT NULL DEFAULT 'STAT',
      indication TEXT NOT NULL,
      prescribed_by TEXT NOT NULL,
      status TEXT NOT NULL CHECK(status IN ('verified_and_dispensed','administered','blocked_contraindicated')),
      pharmacist_note TEXT NOT NULL,
      safety_flags_json TEXT NOT NULL DEFAULT '[]',
      created_at TEXT NOT NULL,
      administered_at TEXT
    );
    CREATE INDEX IF NOT EXISTS idx_prescriptions_session ON prescriptions(session_id, created_at);
    CREATE TABLE IF NOT EXISTS clinical_handovers (
      handover_id TEXT PRIMARY KEY,
      session_id INTEGER NOT NULL,
      institution_id TEXT REFERENCES institutions(institution_id),
      case_id TEXT NOT NULL,
      from_department TEXT NOT NULL,
      to_department TEXT NOT NULL,
      recipient_role TEXT NOT NULL,
      situation TEXT NOT NULL,
      background TEXT NOT NULL,
      assessment TEXT NOT NULL,
      recommendation TEXT NOT NULL,
      senior_response TEXT NOT NULL,
      disposition_action TEXT NOT NULL DEFAULT 'continue_care',
      created_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_handovers_session ON clinical_handovers(session_id, created_at);
    CREATE TABLE IF NOT EXISTS hospital_communications (
      message_id TEXT PRIMARY KEY,
      session_id INTEGER,
      institution_id TEXT REFERENCES institutions(institution_id),
      sender_name TEXT NOT NULL,
      sender_role TEXT NOT NULL,
      channel TEXT NOT NULL DEFAULT 'emergency_team',
      priority TEXT NOT NULL DEFAULT 'normal',
      content TEXT NOT NULL,
      created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS clinical_notes (
      note_id TEXT PRIMARY KEY,
      session_id INTEGER NOT NULL,
      institution_id TEXT REFERENCES institutions(institution_id),
      case_id TEXT NOT NULL,
      note_type TEXT NOT NULL DEFAULT 'doctor_soap_note' CHECK(note_type IN ('triage_note','nursing_assessment','doctor_soap_note','senior_review_note','procedure_note','discharge_summary')),
      subjective TEXT NOT NULL DEFAULT '',
      objective TEXT NOT NULL DEFAULT '',
      assessment TEXT NOT NULL DEFAULT '',
      plan TEXT NOT NULL DEFAULT '',
      author_name TEXT NOT NULL,
      author_role TEXT NOT NULL,
      created_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_clinical_notes_session ON clinical_notes(session_id, created_at);
    CREATE TABLE IF NOT EXISTS investigation_orders (
      order_id TEXT PRIMARY KEY,
      session_id INTEGER NOT NULL,
      institution_id TEXT REFERENCES institutions(institution_id),
      case_id TEXT NOT NULL,
      test_id TEXT NOT NULL,
      test_name TEXT NOT NULL,
      category TEXT NOT NULL,
      specimen TEXT NOT NULL,
      indication TEXT NOT NULL,
      status TEXT NOT NULL DEFAULT 'reported' CHECK(status IN ('ordered','specimen_collected','laboratory_processing','reported','clinically_reviewed')),
      result TEXT NOT NULL,
      interpretation TEXT NOT NULL,
      appropriate INTEGER NOT NULL DEFAULT 1,
      is_critical INTEGER NOT NULL DEFAULT 0,
      critical_alert TEXT,
      ordered_by TEXT NOT NULL,
      processed_by_agent TEXT NOT NULL,
      acknowledged_by TEXT,
      created_at TEXT NOT NULL,
      acknowledged_at TEXT
    );
    CREATE INDEX IF NOT EXISTS idx_investigation_orders_session ON investigation_orders(session_id, created_at);

    CREATE TABLE IF NOT EXISTS osce_stations (
      station_id TEXT PRIMARY KEY,
      title TEXT NOT NULL,
      specialty TEXT NOT NULL,
      case_id TEXT NOT NULL,
      duration_seconds INTEGER NOT NULL DEFAULT 480,
      warning_bell_seconds INTEGER NOT NULL DEFAULT 120,
      candidate_instructions TEXT NOT NULL,
      clinical_scenario TEXT NOT NULL,
      rubric_json TEXT NOT NULL,
      status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active', 'draft', 'retired')),
      created_at TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS osce_evaluations (
      evaluation_id TEXT PRIMARY KEY,
      session_id INTEGER NOT NULL,
      station_id TEXT NOT NULL,
      learner_name TEXT,
      evaluator_role TEXT NOT NULL DEFAULT 'ai_examiner',
      total_score REAL NOT NULL,
      max_score REAL NOT NULL,
      percentage REAL NOT NULL,
      pass_status TEXT NOT NULL CHECK(pass_status IN ('pass', 'borderline', 'fail')),
      critical_fail INTEGER NOT NULL DEFAULT 0,
      critical_reasons_json TEXT NOT NULL DEFAULT '[]',
      domain_scores_json TEXT NOT NULL,
      examiner_feedback TEXT NOT NULL,
      sbar_assessed INTEGER NOT NULL DEFAULT 0,
      created_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_osce_evaluations_session ON osce_evaluations(session_id, created_at);
    """)
    rx_cols = _table_columns(db, "prescriptions")
    if "administered_by" not in rx_cols:
        db.execute("ALTER TABLE prescriptions ADD COLUMN administered_by TEXT")

    eval_cols = _table_columns(db, "osce_evaluations")
    if "faculty_reviewer_name" not in eval_cols:
        db.execute("ALTER TABLE osce_evaluations ADD COLUMN faculty_reviewer_name TEXT")
    if "faculty_notes" not in eval_cols:
        db.execute("ALTER TABLE osce_evaluations ADD COLUMN faculty_notes TEXT")
    if "certified_at" not in eval_cols:
        db.execute("ALTER TABLE osce_evaluations ADD COLUMN certified_at TEXT")
    if "is_certified" not in eval_cols:
        db.execute("ALTER TABLE osce_evaluations ADD COLUMN is_certified INTEGER NOT NULL DEFAULT 0")
    if "institution_id" not in eval_cols:
        db.execute("ALTER TABLE osce_evaluations ADD COLUMN institution_id TEXT")
    if "owner_user_id" not in eval_cols:
        db.execute("ALTER TABLE osce_evaluations ADD COLUMN owner_user_id TEXT")

    # Apply reversible WP-06 strict tenant isolation migration if legacy schema detected
    migrate_hospital_tenant_isolation(db, cases_dict=cases_dict)

    db.execute("CREATE INDEX IF NOT EXISTS idx_osce_evaluations_inst ON osce_evaluations(institution_id, created_at)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_prescriptions_inst ON prescriptions(institution_id, created_at)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_handovers_inst ON clinical_handovers(institution_id, created_at)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_inv_orders_inst ON investigation_orders(institution_id, created_at)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_hosp_comms_inst ON hospital_communications(institution_id, created_at)")

    now = utc_now()
    # Persist read-only demonstration fixtures in hospital_demo_fixtures (NEVER NULL-tenant operational rows!)
    _sync_demo_fixtures(db, cases_dict, now)

    # Seed default OSCE examination stations
    for st in DEFAULT_OSCE_STATIONS:
        db.execute(
            """INSERT OR IGNORE INTO osce_stations(
                 station_id,title,specialty,case_id,duration_seconds,warning_bell_seconds,
                 candidate_instructions,clinical_scenario,rubric_json,status,created_at
               ) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            (
                st["station_id"],
                st["title"],
                st["specialty"],
                st["case_id"],
                st["duration_seconds"],
                st["warning_bell_seconds"],
                st["candidate_instructions"],
                st["clinical_scenario"],
                json.dumps(st["rubric"]),
                "active",
                now,
            ),
        )
    db.commit()
    if db_file:
        _HOSPITAL_SCHEMA_INITIALIZED.add(db_file)


def get_hospital_overview(
    db: sqlite3.Connection,
    institution_id: str | None = None,
    is_production: bool = False,
    *,
    allow_all_tenants: bool = False,
) -> dict[str, Any]:
    """Compute strictly tenant-isolated live hospital census, occupancy, orders, alerts, and sessions."""
    strict_inst = (institution_id or "").strip() or None
    if strict_inst:
        ensure_institution_hospital_seeded(db, strict_inst)
        beds = [dict(r) for r in db.execute(
            "SELECT * FROM hospital_beds WHERE institution_id=? ORDER BY bed_id",
            (strict_inst,),
        ).fetchall()]
        patients = [dict(r) for r in db.execute(
            "SELECT * FROM hospital_patients WHERE institution_id=? ORDER BY created_at DESC LIMIT 50",
            (strict_inst,),
        ).fetchall()]
        sessions = (
            [
                dict(r)
                for r in db.execute(
                    "SELECT id,learner,case_id,mode,created_at,status,events FROM sessions WHERE institution_id=? ORDER BY id DESC LIMIT 50",
                    (strict_inst,),
                ).fetchall()
            ]
            if _table_exists(db, "sessions")
            else []
        )
    elif allow_all_tenants and not is_production:
        beds = [dict(r) for r in db.execute(
            "SELECT * FROM hospital_beds WHERE institution_id IS NOT NULL ORDER BY institution_id, bed_id"
        ).fetchall()]
        patients = [dict(r) for r in db.execute(
            "SELECT * FROM hospital_patients WHERE institution_id IS NOT NULL ORDER BY created_at DESC LIMIT 50"
        ).fetchall()]
        sessions = (
            [
                dict(r)
                for r in db.execute(
                    "SELECT id,learner,case_id,mode,created_at,status,events FROM sessions WHERE institution_id IS NOT NULL ORDER BY id DESC LIMIT 50"
                ).fetchall()
            ]
            if _table_exists(db, "sessions")
            else []
        )
    else:
        beds = []
        patients = []
        sessions = []

    occupied_beds = sum(1 for b in beds if b["status"] == "occupied")
    available_beds = sum(1 for b in beds if b["status"] == "available")
    active_sessions = [s for s in sessions if s["status"] == "active"]
    awaiting_triage = sum(1 for p in patients if p["registration_status"] == "awaiting_triage")
    ed_active = sum(1 for b in beds if b["department_id"] == "resus" and b["status"] == "occupied")

    # Derive dynamic clinical alerts strictly from THIS tenant's patients & sessions (no cross-tenant leakage)
    total_investigations = 0
    critical_results = []
    alerts: list[dict[str, Any]] = []
    for p in patients:
        prio = str(p.get("triage_priority") or "")
        if prio.startswith("P1") or "Immediate" in prio:
            alerts.append(
                {
                    "id": f"alert-{p['patient_id']}",
                    "severity": "critical",
                    "department": p.get("current_department", "resus"),
                    "title": f"High Acuity Alert — {p['full_name']} ({p.get('assigned_bed_id') or p.get('current_department', 'ED')})",
                    "detail": f"{p['chief_complaint']} | Priority: {prio}",
                }
            )
            if len(alerts) >= 6:
                break

    for s in sessions[:20]:
        try:
            evs = json.loads(s.get("events") or "[]")
        except Exception:
            evs = []
        for e in evs:
            if e.get("type") == "investigation":
                total_investigations += 1
                res_txt = str(e.get("result", ""))
                if any(k in res_txt.lower() for k in ["positive", "18.6", "145", "112", "free fluid", "opacity"]):
                    critical_results.append(
                        {
                            "session_id": s["id"],
                            "case_id": s["case_id"],
                            "test_name": e.get("test_name"),
                            "result": res_txt,
                        }
                    )

    if strict_inst:
        blocked_rx = db.execute(
            "SELECT COUNT(*) AS n FROM prescriptions WHERE status='blocked_contraindicated' AND institution_id=?",
            (strict_inst,),
        ).fetchone()["n"]
        total_rx = db.execute("SELECT COUNT(*) AS n FROM prescriptions WHERE institution_id=?", (strict_inst,)).fetchone()["n"]
        total_handovers = db.execute("SELECT COUNT(*) AS n FROM clinical_handovers WHERE institution_id=?", (strict_inst,)).fetchone()["n"]
    elif allow_all_tenants and not is_production:
        blocked_rx = db.execute(
            "SELECT COUNT(*) AS n FROM prescriptions WHERE status='blocked_contraindicated' AND institution_id IS NOT NULL"
        ).fetchone()["n"]
        total_rx = db.execute("SELECT COUNT(*) AS n FROM prescriptions WHERE institution_id IS NOT NULL").fetchone()["n"]
        total_handovers = db.execute("SELECT COUNT(*) AS n FROM clinical_handovers WHERE institution_id IS NOT NULL").fetchone()["n"]
    else:
        blocked_rx = 0
        total_rx = 0
        total_handovers = 0

    # Department breakdown
    dept_summary = {}
    for b in beds:
        did = b["department_id"]
        if did not in dept_summary:
            dept_summary[did] = {
                "department_id": did,
                "department_name": b["department_name"],
                "total_beds": 0,
                "occupied_beds": 0,
                "available_beds": 0,
            }
        dept_summary[did]["total_beds"] += 1
        if b["status"] == "occupied":
            dept_summary[did]["occupied_beds"] += 1
        elif b["status"] == "available":
            dept_summary[did]["available_beds"] += 1

    return {
        "metrics": {
            "total_beds": len(beds),
            "occupied_beds": occupied_beds,
            "available_beds": available_beds,
            "occupancy_rate_percent": round(100 * occupied_beds / max(1, len(beds))),
            "active_patients": len(patients),
            "patients_awaiting_triage": awaiting_triage,
            "emergency_department_active": ed_active,
            "active_clinical_sessions": len(active_sessions),
            "total_clinical_sessions": len(sessions),
            "investigations_processed": total_investigations,
            "critical_results_count": len(critical_results),
            "prescriptions_total": total_rx,
            "pharmacist_safety_interceptions": blocked_rx,
            "completed_handovers": total_handovers,
        },
        "departments": list(dept_summary.values()),
        "beds": beds,
        "patients": patients,
        "critical_results": critical_results[:10],
        "alerts": alerts,
    }


def create_prescription_and_administer(
    db: sqlite3.Connection,
    *,
    session_row: sqlite3.Row,
    case: dict[str, Any],
    med_id: str,
    dose: str | None,
    route: str | None,
    frequency: str,
    indication: str,
    prescribed_by: str,
    auto_administer: bool = True,
    actor_user_id: str | None = None,
    actor_role: str | None = None,
) -> dict[str, Any]:
    """Validate medication catalogue/dose/route/frequency/contraindications/prerequisites, record in ledger, and optionally administer (WP-08)."""
    now = utc_now()
    sid = int(session_row["id"])
    sess_inst = session_row["institution_id"] if "institution_id" in session_row.keys() else None
    actor_uid = actor_user_id or (session_row["owner_user_id"] if "owner_user_id" in session_row.keys() else None)

    def _record_invalid_rejection(exc: medication_safety.MedicationValidationError) -> None:
        encounter_ledger.append_event(
            db,
            sid,
            {
                "at": now,
                "type": "medication_order_rejected",
                "med_id": med_id,
                "dose": dose,
                "route": route,
                "frequency": frequency,
                "code": exc.code,
                "reason": str(exc),
                "prescribed_by": prescribed_by,
            },
            actor_user_id=actor_uid,
            actor_role=actor_role,
        )
        write_audit_event(
            db,
            actor_user_id=actor_uid,
            institution_id=sess_inst,
            action="prescription.rejected",
            resource_type="prescription",
            resource_id=str(med_id),
            outcome="denied",
            metadata_json=json.dumps({"session_id": sid, "med_id": med_id, "code": exc.code, "reason": str(exc)}),
        )

    # 1. Strict formulary catalogue, route, dose, and frequency validation (rejects unknown/malformed orders)
    try:
        med_def, spec = medication_safety.get_catalogue_medication(med_id, PHARMACY_CATALOGUE)
        canonical_med_id = med_def["med_id"]
        med_name = med_def["name"]
        final_route = medication_safety.validate_route(route, med_def, spec)
        final_dose = medication_safety.validate_dose(dose, med_def, spec)
        final_frequency = medication_safety.validate_frequency(frequency)
    except medication_safety.MedicationValidationError as exc:
        _record_invalid_rejection(exc)
        raise

    events = encounter_ledger.get_events(db, sid)
    scn = simulation.resolve_scenario(case["id"], case)
    cur_vitals: dict[str, Any] = {}
    done_interventions: list[str] = []
    if scn:
        st_before = simulation.replay(scn, events)
        cur_before = simulation.current_state(scn, st_before)
        cur_vitals = cur_before.get("vitals") or {}
        done_interventions = list(st_before["done"].keys())

    # 2. Patient-specific contraindications, clinical parameters, and intervention prerequisites
    safety_flags = medication_safety.evaluate_patient_medication_safety(
        case=case,
        scenario=scn,
        med_def=med_def,
        final_dose=final_dose,
        final_route=final_route,
        current_vitals=cur_vitals,
        done_interventions=done_interventions,
    )

    # 3. Prevent duplicate administration unless explicitly permitted by medication spec or scenario
    if auto_administer and not safety_flags:
        try:
            medication_safety.check_duplicate_administration(
                db,
                session_id=sid,
                med_id=canonical_med_id,
                spec=spec,
                scenario=scn,
            )
        except medication_safety.MedicationValidationError as exc:
            _record_invalid_rejection(exc)
            raise

    rx_id = "rx-" + secrets.token_hex(6)

    if safety_flags:
        status = "blocked_contraindicated"
        pharmacist_note = (
            f"Dr. Jean-Luc Habimana (Clinical Pharmacist): ORDER HELD — {' '.join(safety_flags)} "
            "Please select a safe guideline alternative."
        )
        administered_at = None
        sim_state = None
    else:
        status = "administered" if auto_administer else "verified_and_dispensed"
        pharmacist_note = (
            f"Dr. Jean-Luc Habimana (Clinical Pharmacist): Verified '{med_name}' ({final_dose}, {final_route}, {final_frequency}). "
            "No allergy, pregnancy, renal, or haemodynamic contraindications detected. Dispensed to bedside eMAR."
        )
        administered_at = now if auto_administer else None

        # Only alter physiological state after a valid, non-contraindicated, prerequisite-met intervention
        sim_key = med_def.get("sim_intervention")
        if auto_administer and sim_key and scn and sim_key in scn["interventions"]:
            st = simulation.replay(scn, events)
            res = simulation.intervene(scn, st, sim_key)
            encounter_ledger.append_event(
                db,
                sid,
                {
                    "at": now,
                    "type": "sim_intervene",
                    "key": sim_key,
                    "label": f"{res['label']} ({med_name} {final_dose})",
                    "prescription_id": rx_id,
                },
                actor_user_id=actor_uid,
                actor_role=actor_role,
            )
            events = encounter_ledger.get_events(db, sid)
        if scn:
            st_after = simulation.replay(scn, events)
            cur_after = simulation.current_state(scn, st_after)
            sim_state = {**cur_after, "done_interventions": list(st_after["done"].keys())}
        else:
            sim_state = None

    db.execute(
        """INSERT INTO prescriptions(
             prescription_id,session_id,institution_id,case_id,med_id,medication_name,dose,route,
             frequency,indication,prescribed_by,status,pharmacist_note,
             safety_flags_json,created_at,administered_at,administered_by
           ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            rx_id,
            sid,
            sess_inst,
            case["id"],
            canonical_med_id,
            med_name,
            final_dose,
            final_route,
            final_frequency,
            indication,
            prescribed_by,
            status,
            pharmacist_note,
            json.dumps(safety_flags),
            now,
            administered_at,
            prescribed_by if auto_administer and not safety_flags else None,
        ),
    )

    encounter_ledger.append_event(
        db,
        sid,
        {
            "at": now,
            "type": "prescription",
            "prescription_id": rx_id,
            "med_id": canonical_med_id,
            "medication_name": med_name,
            "dose": final_dose,
            "route": final_route,
            "frequency": final_frequency,
            "status": status,
            "prescribed_by": prescribed_by,
            "safety_flags": safety_flags,
        },
        actor_user_id=actor_uid,
        actor_role=actor_role,
    )

    write_audit_event(
        db,
        actor_user_id=actor_uid,
        institution_id=sess_inst,
        action="prescription.created",
        resource_type="prescription",
        resource_id=rx_id,
        outcome="denied" if safety_flags else "success",
        metadata_json=json.dumps({"session_id": sid, "med_id": canonical_med_id, "dose": final_dose, "route": final_route, "status": status}),
    )

    return {
        "prescription_id": rx_id,
        "session_id": sid,
        "med_id": canonical_med_id,
        "medication_name": med_name,
        "dose": final_dose,
        "route": final_route,
        "frequency": final_frequency,
        "indication": indication,
        "status": status,
        "pharmacist_note": pharmacist_note,
        "safety_flags": safety_flags,
        "state": sim_state,
        "created_at": now,
        "administered_at": administered_at,
        "administered_by": prescribed_by if auto_administer and not safety_flags else None,
    }


def administer_prescription(
    db: sqlite3.Connection,
    *,
    session_row: sqlite3.Row,
    case: dict[str, Any],
    prescription_id: str,
    administered_by: str,
    actor_user_id: str | None = None,
    actor_role: str | None = None,
) -> dict[str, Any]:
    """Execute eMAR medication administration for a pharmacist-verified prescription, blocking unsafe/duplicate/prerequisite-unmet transitions."""
    sid = int(session_row["id"])
    sess_inst = (session_row["institution_id"] if "institution_id" in session_row.keys() else None) or None
    if sess_inst:
        rx = db.execute(
            "SELECT * FROM prescriptions WHERE prescription_id=? AND session_id=? AND institution_id=?",
            (prescription_id, sid, sess_inst),
        ).fetchone()
    else:
        rx = db.execute(
            "SELECT * FROM prescriptions WHERE prescription_id=? AND session_id=?",
            (prescription_id, sid),
        ).fetchone()
    if not rx:
        raise LookupError("Prescription not found for this clinical session.")

    if rx["status"] == "blocked_contraindicated":
        raise WorkflowTransitionError(
            f"UNSAFE MEDICATION ADMINISTRATION BLOCKED: Prescription '{rx['medication_name']}' ({prescription_id}) "
            f"was held by the Clinical Pharmacist due to a safety contraindication ({rx['pharmacist_note']}). "
            "Contraindicated orders cannot be administered via eMAR."
        )
    if rx["status"] == "administered":
        raise WorkflowTransitionError(
            f"INVALID eMAR WORKFLOW TRANSITION: Prescription '{rx['medication_name']}' ({prescription_id}) "
            f"has already been administered at {rx['administered_at']}."
        )
    if rx["status"] != "verified_and_dispensed":
        raise WorkflowTransitionError(
            f"INVALID eMAR WORKFLOW TRANSITION: Prescription '{rx['medication_name']}' ({prescription_id}) "
            f"is in status '{rx['status']}' and must be verified and dispensed before administration."
        )

    now = utc_now()
    actor_uid = actor_user_id or (session_row["owner_user_id"] if "owner_user_id" in session_row.keys() else None)
    events = encounter_ledger.get_events(db, sid)
    scn = simulation.resolve_scenario(case["id"], case)

    # Re-validate catalogue entry, duplicate administration, live vitals, and intervention prerequisites at eMAR time
    med_def, spec = medication_safety.get_catalogue_medication(rx["med_id"], PHARMACY_CATALOGUE)
    medication_safety.check_duplicate_administration(
        db,
        session_id=sid,
        med_id=med_def["med_id"],
        spec=spec,
        scenario=scn,
        exclude_prescription_id=prescription_id,
    )

    cur_vitals: dict[str, Any] = {}
    done_interventions: list[str] = []
    if scn:
        st_before = simulation.replay(scn, events)
        cur_before = simulation.current_state(scn, st_before)
        cur_vitals = cur_before.get("vitals") or {}
        done_interventions = list(st_before["done"].keys())

    live_flags = medication_safety.evaluate_patient_medication_safety(
        case=case,
        scenario=scn,
        med_def=med_def,
        final_dose=rx["dose"],
        final_route=rx["route"],
        current_vitals=cur_vitals,
        done_interventions=done_interventions,
    )
    if live_flags:
        encounter_ledger.append_event(
            db,
            sid,
            {
                "at": now,
                "type": "emar_administration_blocked",
                "prescription_id": prescription_id,
                "med_id": rx["med_id"],
                "medication_name": rx["medication_name"],
                "administered_by": administered_by,
                "safety_flags": live_flags,
            },
            actor_user_id=actor_uid,
            actor_role=actor_role,
        )
        write_audit_event(
            db,
            actor_user_id=actor_uid,
            institution_id=sess_inst,
            action="prescription.administration_blocked",
            resource_type="prescription",
            resource_id=prescription_id,
            outcome="denied",
            metadata_json=json.dumps({"session_id": sid, "med_id": rx["med_id"], "flags": live_flags}),
        )
        raise WorkflowTransitionError(
            f"UNSAFE MEDICATION ADMINISTRATION BLOCKED: {' '.join(live_flags)}"
        )

    sim_key = med_def.get("sim_intervention")
    if sim_key and scn and sim_key in scn["interventions"]:
        st = simulation.replay(scn, events)
        res = simulation.intervene(scn, st, sim_key)
        encounter_ledger.append_event(
            db,
            sid,
            {
                "at": now,
                "type": "sim_intervene",
                "key": sim_key,
                "label": f"{res['label']} ({rx['medication_name']} {rx['dose']})",
                "prescription_id": prescription_id,
            },
            actor_user_id=actor_uid,
            actor_role=actor_role,
        )

    encounter_ledger.append_event(
        db,
        sid,
        {
            "at": now,
            "type": "emar_administration",
            "prescription_id": prescription_id,
            "med_id": rx["med_id"],
            "medication_name": rx["medication_name"],
            "dose": rx["dose"],
            "route": rx["route"],
            "administered_by": administered_by,
        },
        actor_user_id=actor_uid,
        actor_role=actor_role,
    )
    if sess_inst:
        db.execute(
            "UPDATE prescriptions SET status='administered', administered_at=?, administered_by=? WHERE prescription_id=? AND session_id=? AND institution_id=?",
            (now, administered_by, prescription_id, sid, sess_inst),
        )
    else:
        db.execute(
            "UPDATE prescriptions SET status='administered', administered_at=?, administered_by=? WHERE prescription_id=? AND session_id=?",
            (now, administered_by, prescription_id, sid),
        )

    events = encounter_ledger.get_events(db, sid)
    if scn:
        st_after = simulation.replay(scn, events)
        cur_after = simulation.current_state(scn, st_after)
        sim_state = {**cur_after, "done_interventions": list(st_after["done"].keys())}
    else:
        sim_state = None

    write_audit_event(
        db,
        actor_user_id=actor_uid,
        institution_id=sess_inst,
        action="prescription.administered",
        resource_type="prescription",
        resource_id=prescription_id,
        outcome="success",
        metadata_json=json.dumps({"session_id": sid, "med_id": rx["med_id"], "administered_by": administered_by}),
    )

    return {
        "prescription_id": prescription_id,
        "session_id": sid,
        "med_id": rx["med_id"],
        "medication_name": rx["medication_name"],
        "dose": rx["dose"],
        "route": rx["route"],
        "status": "administered",
        "administered_at": now,
        "administered_by": administered_by,
        "state": sim_state,
    }


def create_investigation_order(
    db: sqlite3.Connection,
    *,
    session_row: sqlite3.Row,
    case: dict[str, Any],
    test_id: str,
    indication: str,
    ordered_by: str,
) -> dict[str, Any]:
    """Create a tracked laboratory/radiology order with specimen metadata and critical result detection."""
    sid = int(session_row["id"])
    test = case["investigations"].get(test_id)
    configured = bool(test)
    if not test:
        test = {
            "name": test_id,
            "result": "No case-specific result is configured for this test. It has not been performed in this simulation.",
            "interpretation": "Do not infer a diagnosis from an unavailable result. Discuss the indication with an educator.",
            "appropriate": False,
            "why": "This case does not include a validated result for this investigation.",
        }

    cat_meta = next((item for item in INVESTIGATION_CATALOGUE if item["id"] == test_id), None)
    category = cat_meta["category"] if cat_meta else "Diagnostic Investigation"
    specimen = cat_meta["specimen"] if cat_meta else "Clinical specimen"
    is_imaging = any(k in test_id for k in ("xray", "cxr", "ct-", "e-fast", "ultrasound", "mri", "echo"))
    processed_by_agent = "ai_radiologist" if is_imaging else "ai_lab_scientist"

    res_lower = str(test["result"]).lower()
    is_critical = any(
        k in res_lower
        for k in ("18.6", "145", "112", "positive for malaria", "parasites detected", "free fluid", "opacity", "92% on room air", "elevated")
    )
    critical_alert = None
    if is_critical:
        speaker = "Dr. Vikram Patel (Consultant Radiologist)" if is_imaging else "David Mensah (Senior Biomedical Scientist)"
        critical_alert = f"CRITICAL VALUE / ABNORMAL FINDING ALERT from {speaker}: {test['name']} -> {test['result']}"

    order_id = "inv-" + secrets.token_hex(6)
    now = utc_now()
    sess_inst = session_row["institution_id"] if "institution_id" in session_row.keys() else None
    db.execute(
        """INSERT INTO investigation_orders(
             order_id,session_id,institution_id,case_id,test_id,test_name,category,specimen,indication,
             status,result,interpretation,appropriate,is_critical,critical_alert,
             ordered_by,processed_by_agent,created_at
           ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            order_id,
            sid,
            sess_inst,
            case["id"],
            test_id,
            test["name"],
            category,
            specimen,
            indication.strip(),
            "reported",
            test["result"],
            test["interpretation"],
            1 if test.get("appropriate") else 0,
            1 if is_critical else 0,
            critical_alert,
            ordered_by,
            processed_by_agent,
            now,
        ),
    )

    image_available = bool(
        configured
        and test_id in ["chest-xray", "ct-chest", "ct-head", "ct-trauma", "e-fast", "obstetric-ultrasound"]
        and not any(
            term in res_lower
            for term in ["not performed", "not the first priority", "not the immediate next step", "not indicated", "pending"]
        )
    )
    return {
        "order_id": order_id,
        "session_id": sid,
        "test_id": test_id,
        "name": test["name"],
        "category": category,
        "specimen": specimen,
        "specimen_pipeline": ["ordered", "specimen_collected", "laboratory_processing", "reported"],
        "status": "reported",
        "result": test["result"],
        "interpretation": test["interpretation"],
        "appropriate": bool(test.get("appropriate")),
        "configured": configured,
        "is_critical": is_critical,
        "critical_alert": critical_alert,
        "processed_by_agent": processed_by_agent,
        "image_available": image_available,
        "indication_feedback": (
            "The indication is plausible for this case; interpret the result in clinical context."
            if test.get("appropriate")
            else "Review whether this test is indicated now. Avoid unnecessary testing and do not delay stabilization or referral."
        ),
        "created_at": now,
    }


def acknowledge_investigation_order(
    db: sqlite3.Connection,
    *,
    session_row: sqlite3.Row,
    order_id: str,
    acknowledged_by: str,
) -> dict[str, Any]:
    """Mark a reported laboratory or radiology order as clinically reviewed and acknowledged."""
    sid = int(session_row["id"])
    sess_inst = (session_row["institution_id"] if "institution_id" in session_row.keys() else None) or None
    if sess_inst:
        row = db.execute(
            "SELECT * FROM investigation_orders WHERE order_id=? AND session_id=? AND institution_id=?",
            (order_id, sid, sess_inst),
        ).fetchone()
    else:
        row = db.execute(
            "SELECT * FROM investigation_orders WHERE order_id=? AND session_id=?",
            (order_id, sid),
        ).fetchone()
    if not row:
        raise LookupError("Investigation order not found for this clinical session.")

    now = utc_now()
    if sess_inst:
        db.execute(
            "UPDATE investigation_orders SET status='clinically_reviewed', acknowledged_by=?, acknowledged_at=? WHERE order_id=? AND session_id=? AND institution_id=?",
            (acknowledged_by, now, order_id, sid, sess_inst),
        )
    else:
        db.execute(
            "UPDATE investigation_orders SET status='clinically_reviewed', acknowledged_by=?, acknowledged_at=? WHERE order_id=? AND session_id=?",
            (acknowledged_by, now, order_id, sid),
        )
    actor_uid = session_row["owner_user_id"] if "owner_user_id" in session_row.keys() else None
    encounter_ledger.append_event(
        db,
        sid,
        {
            "at": now,
            "type": "investigation_acknowledged",
            "order_id": order_id,
            "test_id": row["test_id"],
            "test_name": row["test_name"],
            "acknowledged_by": acknowledged_by,
        },
        actor_user_id=actor_uid,
    )
    updated = dict(db.execute("SELECT * FROM investigation_orders WHERE order_id=?", (order_id,)).fetchone())
    updated["appropriate"] = bool(updated["appropriate"])
    updated["is_critical"] = bool(updated["is_critical"])
    return updated


def create_clinical_note(
    db: sqlite3.Connection,
    *,
    session_row: sqlite3.Row,
    case: dict[str, Any],
    note_type: str,
    subjective: str,
    objective: str,
    assessment: str,
    plan: str,
    author_name: str,
    author_role: str,
) -> dict[str, Any]:
    """Persist a structured SOAP / Nursing / Senior Review clinical note in the patient encounter record."""
    if not any(x.strip() for x in (subjective, objective, assessment, plan)):
        raise WorkflowTransitionError("Clinical note requires content in at least one SOAP section (Subjective, Objective, Assessment, or Plan).")

    sid = int(session_row["id"])
    sess_inst = (session_row["institution_id"] if "institution_id" in session_row.keys() else None) or None
    note_id = "note-" + secrets.token_hex(6)
    now = utc_now()
    db.execute(
        """INSERT INTO clinical_notes(
             note_id,session_id,institution_id,case_id,note_type,subjective,objective,assessment,plan,
             author_name,author_role,created_at
           ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            note_id,
            sid,
            sess_inst,
            case["id"],
            note_type,
            subjective.strip(),
            objective.strip(),
            assessment.strip(),
            plan.strip(),
            author_name,
            author_role,
            now,
        ),
    )

    actor_uid = session_row["owner_user_id"] if "owner_user_id" in session_row.keys() else None
    encounter_ledger.append_event(
        db,
        sid,
        {
            "at": now,
            "type": "clinical_note",
            "note_id": note_id,
            "note_type": note_type,
            "author_name": author_name,
            "author_role": author_role,
            "subjective": subjective.strip()[:300],
            "objective": objective.strip()[:300],
            "assessment": assessment.strip()[:300],
            "plan": plan.strip()[:300],
            "note": f"S: {subjective.strip()} | O: {objective.strip()} | A: {assessment.strip()} | P: {plan.strip()}",
        },
        actor_user_id=actor_uid,
        actor_role=author_role,
    )

    write_audit_event(
        db,
        actor_user_id=session_row["owner_user_id"] if "owner_user_id" in session_row.keys() else None,
        institution_id=session_row["institution_id"] if "institution_id" in session_row.keys() else None,
        action="clinical_note.created",
        resource_type="clinical_note",
        resource_id=note_id,
        outcome="success",
        metadata_json=json.dumps({"session_id": sid, "note_type": note_type, "author_role": author_role}),
    )

    return {
        "note_id": note_id,
        "session_id": sid,
        "case_id": case["id"],
        "note_type": note_type,
        "subjective": subjective.strip(),
        "objective": objective.strip(),
        "assessment": assessment.strip(),
        "plan": plan.strip(),
        "author_name": author_name,
        "author_role": author_role,
        "created_at": now,
    }


def record_sbar_and_disposition(
    db: sqlite3.Connection,
    *,
    session_row: sqlite3.Row,
    case: dict[str, Any],
    from_department: str,
    to_department: str,
    recipient_role: str,
    situation: str,
    background: str,
    assessment: str,
    recommendation: str,
    disposition_action: str = "transfer",
    target_bed_id: str | None = None,
) -> dict[str, Any]:
    """Persist structured SBAR handover, enforce workflow safety gates, allocate/transfer hospital bed, and return Senior Consultant feedback."""
    sid = int(session_row["id"])
    actor_uid = session_row["owner_user_id"] if "owner_user_id" in session_row.keys() else None
    events = encounter_ledger.get_events(db, sid)
    scn = simulation.resolve_scenario(case["id"], case)
    st = simulation.replay(scn, events)
    cur = simulation.current_state(scn, st)
    done = list(st["done"].keys())
    news2 = calculate_news2(cur["vitals"], "oxygen" in done)
    now = utc_now()

    # Workflow Transition Gate 1: Cannot transfer, admit, or discharge before any triage or clinical assessment
    clinical_event_types = {
        e.get("type")
        for e in events
        if e.get("type") in ("triage", "chat", "sim_examine", "sim_intervene", "investigation", "prescription", "clinical_note", "emar_administration")
    }
    agent_consult_count = db.execute("SELECT COUNT(*) AS n FROM agent_interactions WHERE session_id=?", (sid,)).fetchone()["n"]
    if disposition_action in ("admit", "transfer", "discharge") and not clinical_event_types and agent_consult_count == 0:
        raise WorkflowTransitionError(
            "INVALID WORKFLOW TRANSITION BLOCKED: Patient cannot be admitted, transferred, or discharged before initial triage or bedside clinical assessment has been performed."
        )

    # Workflow Transition Gate 2: Cannot discharge home a physiologically unstable or high-acuity patient
    vitals = cur.get("vitals", {})
    spo2 = int(vitals.get("spo2", 98))
    sbp = int(vitals.get("sbp", 115))
    if disposition_action == "discharge" and (
        cur.get("status") in ("unstable", "deteriorating", "critical")
        or news2["total"] >= 5
        or spo2 < 92
        or sbp <= 90
        or sbp >= 160
    ):
        raise WorkflowTransitionError(
            f"UNSAFE DISCHARGE TRANSITION BLOCKED: Patient is physiologically unstable or high-risk "
            f"(status='{cur.get('status')}', NEWS2={news2['total']}, SpO2={spo2}%, BP={sbp}/{vitals.get('dbp', 70)} mmHg). "
            "Emergency patients with acute instability cannot be discharged; stabilize the patient and arrange inpatient/ICU admission or transfer."
        )

    # Evaluate SBAR completeness
    completeness = sum(1 for field in (situation, background, assessment, recommendation) if len(field.strip()) >= 8)
    if completeness == 4:
        senior_resp = (
            f"Dr. Eleanor Vance (Senior Consultant): Clear, well-structured SBAR handover received. "
            f"Patient physiological status is '{cur['status']}' (NEWS2 {news2['total']}). "
            f"Disposition '{disposition_action}' to '{to_department.upper()}' is approved."
        )
    else:
        senior_resp = (
            f"Dr. Eleanor Vance (Senior Consultant): Handover logged, though {4 - completeness} SBAR section(s) were brief. "
            f"Always state current vitals (NEWS2 {news2['total']}) and specific time-critical recommendations."
        )

    # Record escalation intervention if not already done
    if scn and "escalate" in scn["interventions"] and "escalate" not in st["done"]:
        encounter_ledger.append_event(
            db,
            sid,
            {"at": now, "type": "sim_intervene", "key": "escalate", "label": "Call senior help / SBAR escalation"},
            actor_user_id=actor_uid,
            department=from_department,
        )

    handover_id = "sbar-" + secrets.token_hex(6)
    sess_inst = session_row["institution_id"] if "institution_id" in session_row.keys() else None
    db.execute(
        """INSERT INTO clinical_handovers(
             handover_id,session_id,institution_id,case_id,from_department,to_department,recipient_role,
             situation,background,assessment,recommendation,senior_response,
             disposition_action,created_at
           ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            handover_id,
            sid,
            sess_inst,
            case["id"],
            from_department,
            to_department,
            recipient_role,
            situation.strip(),
            background.strip(),
            assessment.strip(),
            recommendation.strip(),
            senior_resp,
            disposition_action,
            now,
        ),
    )

    # Strictly tenant-scoped hospital bed allocation & patient disposition (WP-06)
    allocated_bed = None
    if not sess_inst:
        raise WorkflowTransitionError(
            "Session lacks explicit institutional ownership; hospital bed allocation and disposition are blocked."
        )
    ensure_institution_hospital_seeded(db, sess_inst)

    if disposition_action in ("admit", "transfer"):
        if target_bed_id:
            bed_row = db.execute(
                "SELECT * FROM hospital_beds WHERE institution_id=? AND bed_id=?",
                (sess_inst, target_bed_id),
            ).fetchone()
            if not bed_row:
                raise WorkflowTransitionError(
                    f"Requested bed '{target_bed_id}' does not exist in your institution."
                )
        else:
            bed_row = db.execute(
                "SELECT * FROM hospital_beds WHERE institution_id=? AND department_id=? AND status='available' ORDER BY bed_id LIMIT 1",
                (sess_inst, to_department),
            ).fetchone()
        if bed_row:
            allocated_bed = bed_row["bed_id"]
            db.execute(
                "UPDATE hospital_beds SET status='occupied', session_id=?, case_id=?, updated_at=? WHERE institution_id=? AND bed_id=?",
                (sid, case["id"], now, sess_inst, allocated_bed),
            )
        db.execute(
            "UPDATE hospital_patients SET current_department=?, assigned_bed_id=COALESCE(?, assigned_bed_id), registration_status='admitted', updated_at=? WHERE institution_id=? AND case_id=?",
            (to_department, allocated_bed, now, sess_inst, case["id"]),
        )
    elif disposition_action == "discharge":
        db.execute(
            "UPDATE hospital_beds SET status='available', session_id=NULL, updated_at=? WHERE institution_id=? AND session_id=?",
            (now, sess_inst, sid),
        )
        db.execute(
            "UPDATE hospital_patients SET registration_status='discharged', updated_at=? WHERE institution_id=? AND case_id=?",
            (now, sess_inst, case["id"]),
        )

    encounter_ledger.append_event(
        db,
        sid,
        {
            "at": now,
            "type": "handover_disposition",
            "handover_id": handover_id,
            "from_department": from_department,
            "to_department": to_department,
            "disposition_action": disposition_action,
            "allocated_bed": allocated_bed,
            "situation": situation[:200],
            "recommendation": recommendation[:200],
        },
        actor_user_id=actor_uid,
        department=to_department,
    )
    events = encounter_ledger.get_events(db, sid)

    write_audit_event(
        db,
        actor_user_id=session_row["owner_user_id"] if "owner_user_id" in session_row.keys() else None,
        institution_id=session_row["institution_id"] if "institution_id" in session_row.keys() else None,
        action="handover.disposition",
        resource_type="clinical_handover",
        resource_id=handover_id,
        outcome="success",
        metadata_json=json.dumps({"session_id": sid, "disposition_action": disposition_action, "to_department": to_department, "allocated_bed": allocated_bed}),
    )

    st_final = simulation.replay(scn, events)
    cur_final = simulation.current_state(scn, st_final)
    return {
        "handover_id": handover_id,
        "session_id": sid,
        "from_department": from_department,
        "to_department": to_department,
        "disposition_action": disposition_action,
        "allocated_bed": allocated_bed,
        "senior_response": senior_resp,
        "completeness_score": f"{completeness}/4",
        "state": {**cur_final, "done_interventions": list(st_final["done"].keys())},
        "created_at": now,
    }


def evaluate_session_workflow(
    db: sqlite3.Connection,
    *,
    session_row: sqlite3.Row,
    case: dict[str, Any],
) -> dict[str, Any]:
    """Evaluate all 15 hospital workflow stages for a session, returning stage status, transitions, and safety gates."""
    sid = int(session_row["id"])
    events = encounter_ledger.get_events(db, sid)
    scn = simulation.resolve_scenario(case["id"], case)
    st = simulation.replay(scn, events)
    cur = simulation.current_state(scn, st)
    done = list(st["done"].keys())
    news2 = calculate_news2(cur["vitals"], "oxygen" in done)

    sess_inst = (session_row["institution_id"] if "institution_id" in session_row.keys() else None) or None
    if sess_inst:
        ensure_institution_hospital_seeded(db, sess_inst)
        patient_row = db.execute(
            "SELECT * FROM hospital_patients WHERE institution_id=? AND case_id=?",
            (sess_inst, case["id"]),
        ).fetchone()
        triage_rows = db.execute(
            "SELECT * FROM triage_records WHERE session_id=? AND institution_id=? ORDER BY created_at",
            (sid, sess_inst),
        ).fetchall()
        note_rows = db.execute(
            "SELECT * FROM clinical_notes WHERE session_id=? AND institution_id=? ORDER BY created_at",
            (sid, sess_inst),
        ).fetchall()
        inv_rows = db.execute(
            "SELECT * FROM investigation_orders WHERE session_id=? AND institution_id=? ORDER BY created_at",
            (sid, sess_inst),
        ).fetchall()
        rx_rows = db.execute(
            "SELECT * FROM prescriptions WHERE session_id=? AND institution_id=? ORDER BY created_at",
            (sid, sess_inst),
        ).fetchall()
        ho_rows = db.execute(
            "SELECT * FROM clinical_handovers WHERE session_id=? AND institution_id=? ORDER BY created_at",
            (sid, sess_inst),
        ).fetchall()
    else:
        patient_row = None
        triage_rows = db.execute("SELECT * FROM triage_records WHERE session_id=? ORDER BY created_at", (sid,)).fetchall()
        note_rows = db.execute("SELECT * FROM clinical_notes WHERE session_id=? ORDER BY created_at", (sid,)).fetchall()
        inv_rows = db.execute("SELECT * FROM investigation_orders WHERE session_id=? ORDER BY created_at", (sid,)).fetchall()
        rx_rows = db.execute("SELECT * FROM prescriptions WHERE session_id=? ORDER BY created_at", (sid,)).fetchall()
        ho_rows = db.execute("SELECT * FROM clinical_handovers WHERE session_id=? ORDER BY created_at", (sid,)).fetchall()
    agent_rows = db.execute("SELECT * FROM agent_interactions WHERE session_id=? ORDER BY created_at", (sid,)).fetchall()

    has_triage = len(triage_rows) > 0 or any(e.get("type") == "triage" for e in events)
    has_nursing = (
        has_triage
        or any(r["agent_id"] == "ai_nurse" for r in agent_rows)
        or any(r["note_type"] == "nursing_assessment" for r in note_rows)
        or any(e.get("type") == "sim_examine" and str(e.get("key", "")).startswith("measure:") for e in events)
    )
    has_chat = any(e.get("type") == "chat" for e in events)
    has_exam = any(e.get("type") == "sim_examine" for e in events)
    has_inv_ordered = len(inv_rows) > 0 or any(e.get("type") == "investigation" for e in events)
    has_inv_processed = len(inv_rows) > 0 or any(e.get("type") == "investigation" for e in events)
    has_inv_ack = any(r["status"] == "clinically_reviewed" for r in inv_rows) or any(e.get("type") == "investigation_acknowledged" for e in events)
    has_notes = len(note_rows) > 0 or any(e.get("type") == "clinical_note" for e in events)
    has_doc_consult = any(r["agent_id"] in ("ai_doctor", "ai_senior_doctor") for r in agent_rows)
    has_rx_or_intv = len(rx_rows) > 0 or any(e.get("type") in ("sim_intervene", "prescription", "emar_administration") for e in events)
    has_reassessment = (
        sum(1 for e in events if e.get("type") in ("sim_examine", "chat", "sim_intervene")) >= 2
        or any(d in done for d in ("monitoring", "oxygen", "fluids"))
    )
    has_disposition = len(ho_rows) > 0 or any(e.get("type") == "handover_disposition" for e in events)
    has_debrief = session_row["status"] == "completed" or any(e.get("type") == "session_finished" for e in events)

    stage_completion_map = {
        "registration": bool(patient_row),
        "emergency_arrival": True,
        "triage": has_triage,
        "nursing_assessment": has_nursing,
        "doctor_consultation": has_chat,
        "clinical_examination": has_exam,
        "investigation_ordering": has_inv_ordered,
        "lab_radiology_processing": has_inv_processed,
        "clinical_review": has_notes or has_inv_ack,
        "diagnosis_management": has_notes or has_doc_consult or has_debrief,
        "medication_treatment": has_rx_or_intv,
        "monitoring_reassessment": has_reassessment,
        "disposition_decision": has_disposition,
        "handover": has_disposition,
        "clinical_debriefing": has_debrief,
    }

    stages_status = []
    current_stage = None
    for spec in WORKFLOW_STAGES:
        done_flag = stage_completion_map.get(spec["stage_id"], False)
        if done_flag:
            st_label = "completed"
        elif current_stage is None:
            st_label = "in_progress"
            current_stage = spec["stage_id"]
        else:
            st_label = "pending"
        stages_status.append({**spec, "status": st_label})

    if current_stage is None:
        current_stage = "clinical_debriefing"

    vitals = cur.get("vitals", {})
    spo2 = int(vitals.get("spo2", 98))
    sbp = int(vitals.get("sbp", 115))
    unstable_for_discharge = (
        cur.get("status") in ("unstable", "deteriorating", "critical")
        or news2["total"] >= 5
        or spo2 < 92
        or sbp <= 90
        or sbp >= 160
    )
    has_any_assessment = has_triage or has_nursing or has_chat or has_exam or has_inv_ordered or has_rx_or_intv

    unacknowledged_critical = sum(1 for r in inv_rows if r["is_critical"] and r["status"] != "clinically_reviewed")
    pending_emar = sum(1 for r in rx_rows if r["status"] == "verified_and_dispensed")

    return {
        "session_id": sid,
        "case_id": case["id"],
        "current_stage_id": current_stage,
        "completed_stages_count": sum(1 for s in stages_status if s["status"] == "completed"),
        "total_stages_count": len(WORKFLOW_STAGES),
        "stages": stages_status,
        "safety_gates": {
            "transfer_or_admission_allowed": has_any_assessment,
            "transfer_block_reason": None if has_any_assessment else "Initial triage or bedside clinical assessment required before transfer or admission.",
            "discharge_allowed": has_any_assessment and not unstable_for_discharge,
            "discharge_block_reason": (
                f"Patient physiologically unstable/high-risk (status='{cur.get('status')}', NEWS2={news2['total']}, SpO2={spo2}%, BP={sbp}/{vitals.get('dbp', 70)} mmHg). Stabilize and admit/transfer instead of discharging."
                if unstable_for_discharge
                else (None if has_any_assessment else "Initial clinical assessment required before discharge.")
            ),
            "unacknowledged_critical_results": unacknowledged_critical,
            "pending_emar_prescriptions": pending_emar,
        },
    }


def get_osce_stations(db: sqlite3.Connection) -> list[dict[str, Any]]:
    """Retrieve all active OSCE assessment stations."""
    rows = db.execute("SELECT * FROM osce_stations WHERE status='active' ORDER BY station_id").fetchall()
    res = []
    for r in rows:
        d = dict(r)
        d["rubric"] = json.loads(d["rubric_json"])
        d["pass_mark"] = d["rubric"].get("pass_mark", 70.0)
        res.append(d)
    return res


def get_osce_station(db: sqlite3.Connection, station_id: str) -> dict[str, Any] | None:
    """Retrieve specific OSCE assessment station by station ID."""
    row = db.execute("SELECT * FROM osce_stations WHERE station_id=?", (station_id,)).fetchone()
    if not row:
        return None
    d = dict(row)
    d["rubric"] = json.loads(d["rubric_json"])
    d["pass_mark"] = d["rubric"].get("pass_mark", 70.0)
    return d


def get_osce_evaluation_for_session(db: sqlite3.Connection, session_id: int) -> dict[str, Any] | None:
    """Retrieve existing OSCE evaluation for a simulation session."""
    row = db.execute("SELECT * FROM osce_evaluations WHERE session_id=? ORDER BY created_at DESC LIMIT 1", (session_id,)).fetchone()
    if not row:
        return None
    d = dict(row)
    d["critical_reasons"] = json.loads(d["critical_reasons_json"])
    d["domain_scores"] = json.loads(d["domain_scores_json"])
    return d


def list_osce_evaluations(
    db: sqlite3.Connection,
    limit: int = 100,
    station_id: str | None = None,
    institution_id: str | None = None,
    strict_tenant: bool = False,
) -> list[dict[str, Any]]:
    """List student OSCE evaluations for educator review, scoped by institution."""
    clauses: list[str] = []
    params: list[Any] = []
    if strict_tenant:
        if not institution_id:
            return []
        clauses.append("COALESCE(e.institution_id, s.institution_id) = ?")
        params.append(institution_id)
    elif institution_id:
        clauses.append("COALESCE(e.institution_id, s.institution_id) = ?")
        params.append(institution_id)
    if station_id:
        clauses.append("e.station_id = ?")
        params.append(station_id)
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    rows = db.execute(
        f"""SELECT e.* FROM osce_evaluations e
            LEFT JOIN sessions s ON s.id = e.session_id
            {where}
            ORDER BY e.created_at DESC LIMIT ?""",
        params + [limit],
    ).fetchall()
    res = []
    for r in rows:
        d = dict(r)
        d["critical_reasons"] = json.loads(d["critical_reasons_json"])
        d["domain_scores"] = json.loads(d["domain_scores_json"])
        res.append(d)
    return res


def evaluate_osce_session(
    db: sqlite3.Connection,
    session_id: int,
    station_id: str | None = None,
    evaluator_role: str = "ai_examiner",
    cases_dict: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Perform objective clinical OSCE marking against standardized domain checklists and safety gates."""
    sess_row = db.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
    if not sess_row:
        raise ValueError(f"Session {session_id} not found.")

    case_id = sess_row["case_id"]
    learner_name = sess_row["learner"] or "Medical Student"

    # Match station
    st_row = None
    if station_id:
        st_row = db.execute("SELECT * FROM osce_stations WHERE station_id=?", (station_id,)).fetchone()
    if not st_row:
        st_row = db.execute("SELECT * FROM osce_stations WHERE case_id=?", (case_id,)).fetchone()
    if not st_row:
        st_row = db.execute("SELECT * FROM osce_stations ORDER BY station_id LIMIT 1").fetchone()

    st = dict(st_row)
    rubric = json.loads(st["rubric_json"])
    resolved_station_id = st["station_id"]

    # Gather session artefacts
    events = encounter_ledger.get_events(db, session_id)
    inv_orders = [dict(r) for r in db.execute("SELECT * FROM investigation_orders WHERE session_id=?", (session_id,)).fetchall()]
    rx_orders = [dict(r) for r in db.execute("SELECT * FROM prescriptions WHERE session_id=?", (session_id,)).fetchall()]
    notes = [dict(r) for r in db.execute("SELECT * FROM clinical_notes WHERE session_id=?", (session_id,)).fetchall()]
    handovers = [dict(r) for r in db.execute("SELECT * FROM clinical_handovers WHERE session_id=?", (session_id,)).fetchall()]

    critical_reasons = []

    # Domain 1: Communication & Professionalism (20 pts)
    # Check learner dialogue for intro, consent, empathy, questions
    comm_score = 0
    learner_utterances = [
        str(e.get("student_message") or e.get("message") or e.get("content") or "").lower()
        for e in events
        if e.get("type") in ("chat", "user_msg") or "student_message" in e
    ]

    has_intro = any(any(k in u for k in ["i am", "my name", "doctor", "hello", "good morning", "good afternoon"]) for u in learner_utterances)
    if has_intro:
        comm_score += 5

    has_consent = any(any(k in u for k in ["consent", "permission", "examine you", "can i ask", "may i"]) for u in learner_utterances)
    if has_consent:
        comm_score += 5

    has_empathy = any(any(k in u for k in ["comfortable", "help you", "pain", "breath", "worry", "here to help", "take your time"]) for u in learner_utterances)
    if has_empathy or len(learner_utterances) >= 4:
        comm_score += 5

    has_history = len(learner_utterances) >= 2 or any(any(k in u for k in ["start", "when", "how long", "chest", "fever", "allerg", "medic"]) for u in learner_utterances)
    if has_history:
        comm_score += 5

    comm_score = min(20, comm_score)

    # Domain 2: Systematic ABCDE Physical Examination (25 pts)
    abcde_score = 0
    exam_events = [e for e in events if e.get("type") in ("exam", "examine", "command", "palpate", "auscultate", "inspect", "measure", "sim_examine")]
    exam_actions = {str(e.get("action") or e.get("key") or e.get("finding") or "").lower() for e in exam_events}

    # Airway / Breathing (effort, chest auscultation, deep breath)
    has_resp_exam = any(any(k in a for k in ["auscultate", "crackles", "breath", "respiratory", "airway", "lungs", "vesicular"]) for a in exam_actions)
    if has_resp_exam:
        abcde_score += 6

    # Bilateral chest auscultation specific
    has_chest_ausc = any("auscultate" in a for a in exam_actions)
    if has_chest_ausc:
        abcde_score += 5

    # Circulation (pulse, BP, CRT)
    has_circ_exam = any(any(k in a for k in ["radial", "carotid", "pulse", "blood pressure", "bp", "crt", "refill", "perfusion"]) for a in exam_actions)
    if has_circ_exam:
        abcde_score += 5

    # Disability (GCS, pupils, glucose, motor)
    has_neuro_exam = any(any(k in a for k in ["pupil", "glucose", "gcs", "squeeze", "conscious", "motor", "neuro"]) for a in exam_actions)
    if has_neuro_exam or any("glucose" in o.get("test_id", "") for o in inv_orders):
        abcde_score += 5

    # Exposure / Temperature
    has_temp_exam = any(any(k in a for k in ["temp", "thermometer", "pyrexia", "fever", "skin", "edema", "abdomen"]) for a in exam_actions)
    if has_temp_exam:
        abcde_score += 4

    abcde_score = min(25, abcde_score)

    # Domain 3: Diagnostic Investigations & Indication Justification (20 pts)
    diag_score = 0
    ordered_test_ids = {o.get("test_id", "").lower() for o in inv_orders}
    appropriate_orders = [o for o in inv_orders if o.get("appropriate", 1)]
    inappropriate_orders = [o for o in inv_orders if not o.get("appropriate", 1)]

    if len(appropriate_orders) >= 3:
        diag_score += 12
    elif len(appropriate_orders) >= 1:
        diag_score += 7

    # Indication quality
    has_indications = any(bool(o.get("indication", "").strip()) for o in inv_orders)
    if has_indications:
        diag_score += 4

    # Critical diagnostic tests (e.g. ABG or ECG or cultures or bedside ultrasound depending on case)
    has_priority_test = any(t in ordered_test_ids for t in ["blood-gas", "ecg-12lead", "blood-culture", "e-fast", "glucose", "chest-xray"])
    if has_priority_test:
        diag_score += 4

    # Inappropriate test penalty
    if inappropriate_orders:
        for inapp in inappropriate_orders:
            if "ct" in inapp.get("test_id", "").lower() and case_id in ("respiratory-severe-001", "dka-001", "trauma-001", "pph-001"):
                critical_reasons.append(f"Unsafe or inappropriate imaging requested in unstable patient: {inapp.get('test_name')}")
        diag_score = max(0, diag_score - len(inappropriate_orders) * 2)

    diag_score = min(20, diag_score)

    # Domain 4: Acute Resuscitation & Patient Safety (20 pts)
    stab_score = 0
    # Oxygen delivery check
    has_oxygen = any(
        (e.get("action") == "oxygen" or e.get("type") == "intervention" and "oxygen" in str(e).lower())
        for e in events
    ) or any("oxygen" in r.get("med_id", "") for r in rx_orders)
    if has_oxygen:
        stab_score += 6

    # IV access, fluids or acute medications administered
    administered_rxs = [r for r in rx_orders if r.get("status") == "administered"]
    if administered_rxs:
        stab_score += 8
    elif rx_orders:
        stab_score += 4

    # Absence of contraindications / safety gate respect
    blocked_rxs = [r for r in rx_orders if r.get("status") == "blocked_contraindicated"]
    if blocked_rxs:
        critical_reasons.append(f"Attempted contraindicated medication: {blocked_rxs[0].get('medication_name')} ({blocked_rxs[0].get('pharmacist_note')})")
    else:
        stab_score += 6

    stab_score = min(20, stab_score)

    # Domain 5: Structured SBAR Handover & Escalation (15 pts)
    sbar_score = 0
    sbar_assessed = 0

    if handovers:
        h = handovers[0]
        sbar_assessed = 1
        if bool(h.get("situation", "").strip()):
            sbar_score += 4
        if bool(h.get("background", "").strip()):
            sbar_score += 4
        if bool(h.get("assessment", "").strip()):
            sbar_score += 4
        if bool(h.get("recommendation", "").strip()):
            sbar_score += 3
    elif notes:
        sbar_assessed = 1
        n = notes[0]
        if bool(n.get("subjective", "").strip()) and bool(n.get("objective", "").strip()):
            sbar_score += 8
        if bool(n.get("assessment", "").strip()):
            sbar_score += 4
        if bool(n.get("plan", "").strip()):
            sbar_score += 3
    else:
        # Check dialogue for SBAR keywords
        has_sbar_words = any(any(k in u for k in ["sbar", "situation", "background", "recommend", "escalat", "senior"]) for u in learner_utterances)
        if has_sbar_words:
            sbar_score = 8
            sbar_assessed = 1
        else:
            sbar_score = 0

    sbar_score = min(15, sbar_score)

    # Check discharge safety
    sess_cols = set(sess_row.keys())
    cur_state = json.loads(sess_row["state"] or "{}") if ("state" in sess_cols and sess_row["state"]) else {}
    if cur_state.get("status") in ("unstable", "critical", "deteriorating"):
        discharged_event = any(e.get("action") == "discharge" for e in events)
        if discharged_event:
            critical_reasons.append("Premature discharge of physiologically unstable patient")

    critical_fail = 1 if len(critical_reasons) > 0 else 0
    raw_total = comm_score + abcde_score + diag_score + stab_score + sbar_score
    max_score = 100.0

    if critical_fail:
        total_score = min(45.0, float(raw_total))
        percentage = round((total_score / max_score) * 100.0, 1)
        pass_status = "fail"
    else:
        total_score = float(raw_total)
        percentage = round((total_score / max_score) * 100.0, 1)
        if percentage >= rubric.get("pass_mark", 70):
            pass_status = "pass"
        elif percentage >= 60:
            pass_status = "borderline"
        else:
            pass_status = "fail"

    domain_scores = [
        {"domain_id": "communication", "title": "Communication & Professionalism", "score": comm_score, "max_score": 20, "percentage": round((comm_score / 20) * 100)},
        {"domain_id": "abcde_assessment", "title": "Systematic ABCDE Physical Examination", "score": abcde_score, "max_score": 25, "percentage": round((abcde_score / 25) * 100)},
        {"domain_id": "diagnostic_justification", "title": "Targeted Investigations & Indication Justification", "score": diag_score, "max_score": 20, "percentage": round((diag_score / 20) * 100)},
        {"domain_id": "acute_stabilization", "title": "Acute Resuscitation & Patient Safety", "score": stab_score, "max_score": 20, "percentage": round((stab_score / 20) * 100)},
        {"domain_id": "sbar_handover", "title": "Structured SBAR Handover & Escalation", "score": sbar_score, "max_score": 15, "percentage": round((sbar_score / 15) * 100)},
    ]

    feedback_parts = []
    if pass_status == "pass":
        feedback_parts.append(f"Excellent clinical performance ({percentage}%). Demonstrated clear systematic ABCDE management and timely resuscitation.")
    elif pass_status == "borderline":
        feedback_parts.append(f"Borderline clinical performance ({percentage}%). Core concepts demonstrated, but requires faster stabilization and comprehensive SBAR handover.")
    else:
        feedback_parts.append(f"Unsatisfactory performance ({percentage}%). Did not meet passing threshold.")

    if critical_reasons:
        feedback_parts.append(f"CRITICAL SAFETY FAILURES DETECTED: {'; '.join(critical_reasons)}.")

    if comm_score < 14:
        feedback_parts.append("Recommendation: Practice explicit identity verification, patient consent, and structured history taking.")
    if abcde_score < 18:
        feedback_parts.append("Recommendation: Perform complete bilateral auscultation and peripheral perfusion checks (radial pulse, CRT, BP).")
    if diag_score < 14:
        feedback_parts.append("Recommendation: Ensure urgent diagnostic tests (blood gas, ECG, cultures) are ordered promptly with documented indications.")
    if stab_score < 14:
        feedback_parts.append("Recommendation: Administer high-flow oxygen and confirm STAT medication administration via eMAR immediately.")
    if sbar_score < 10:
        feedback_parts.append("Recommendation: Practice delivering concise SBAR handovers to senior clinicians covering Situation, Background, Assessment, and Recommendation.")

    examiner_feedback = " ".join(feedback_parts)
    eval_id = f"eval-{secrets.token_hex(6)}"
    now = utc_now()
    sess_inst = sess_row["institution_id"] if "institution_id" in sess_row.keys() else None
    sess_owner = sess_row["owner_user_id"] if "owner_user_id" in sess_row.keys() else None

    db.execute(
        """INSERT INTO osce_evaluations(
             evaluation_id,session_id,institution_id,owner_user_id,station_id,learner_name,evaluator_role,total_score,
             max_score,percentage,pass_status,critical_fail,critical_reasons_json,
             domain_scores_json,examiner_feedback,sbar_assessed,created_at
           ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            eval_id,
            session_id,
            sess_inst,
            sess_owner,
            resolved_station_id,
            learner_name,
            evaluator_role,
            total_score,
            max_score,
            percentage,
            pass_status,
            critical_fail,
            json.dumps(critical_reasons),
            json.dumps(domain_scores),
            examiner_feedback,
            sbar_assessed,
            now,
        ),
    )
    db.commit()

    return {
        "evaluation_id": eval_id,
        "session_id": session_id,
        "institution_id": sess_inst,
        "station_id": resolved_station_id,
        "station_title": st["title"],
        "specialty": st["specialty"],
        "learner_name": learner_name,
        "evaluator_role": evaluator_role,
        "total_score": total_score,
        "max_score": max_score,
        "percentage": percentage,
        "pass_status": pass_status,
        "critical_fail": bool(critical_fail),
        "critical_reasons": critical_reasons,
        "domain_scores": domain_scores,
        "examiner_feedback": examiner_feedback,
        "sbar_assessed": bool(sbar_assessed),
        "created_at": now,
    }


def review_osce_evaluation(
    db: sqlite3.Connection,
    evaluation_id: str,
    faculty_reviewer_name: str,
    faculty_notes: str,
    adjusted_scores: dict[str, float] | None = None,
    is_certified: bool = True,
    actor_institution_id: str | None = None,
    strict_tenant: bool = False,
) -> dict[str, Any]:
    """Faculty review, manual score adjustment, and certification of an OSCE evaluation."""
    row = db.execute(
        """SELECT e.*, COALESCE(e.institution_id, s.institution_id) AS resolved_institution_id
           FROM osce_evaluations e LEFT JOIN sessions s ON s.id = e.session_id
           WHERE e.evaluation_id=?""",
        (evaluation_id,),
    ).fetchone()
    if not row:
        raise ValueError(f"OSCE evaluation {evaluation_id} not found.")
    if strict_tenant and (not actor_institution_id or row["resolved_institution_id"] != actor_institution_id):
        raise ValueError(f"OSCE evaluation {evaluation_id} not found in your institution.")
    if actor_institution_id and row["resolved_institution_id"] and row["resolved_institution_id"] != actor_institution_id:
        raise ValueError(f"OSCE evaluation {evaluation_id} not found in your institution.")

    d = dict(row)
    domain_scores = json.loads(d["domain_scores_json"])
    critical_reasons = json.loads(d["critical_reasons_json"])
    now = utc_now()

    if adjusted_scores:
        for ds in domain_scores:
            did = ds["domain_id"]
            if did in adjusted_scores:
                new_score = max(0.0, min(float(ds["max_score"]), float(adjusted_scores[did])))
                ds["score"] = new_score
                ds["percentage"] = round((new_score / ds["max_score"]) * 100)

        raw_total = sum(ds["score"] for ds in domain_scores)
        max_score = 100.0
        if d["critical_fail"]:
            total_score = min(45.0, raw_total)
            percentage = round((total_score / max_score) * 100.0, 1)
            pass_status = "fail"
        else:
            total_score = float(raw_total)
            percentage = round((total_score / max_score) * 100.0, 1)
            pass_status = "pass" if percentage >= 70.0 else ("borderline" if percentage >= 60.0 else "fail")
    else:
        total_score = d["total_score"]
        percentage = d["percentage"]
        pass_status = d["pass_status"]

    certified_flag = 1 if is_certified else 0
    db.execute(
        """UPDATE osce_evaluations
           SET faculty_reviewer_name=?, faculty_notes=?, certified_at=?, is_certified=?,
               total_score=?, percentage=?, pass_status=?, domain_scores_json=?
           WHERE evaluation_id=?""",
        (
            faculty_reviewer_name,
            faculty_notes,
            now if is_certified else None,
            certified_flag,
            total_score,
            percentage,
            pass_status,
            json.dumps(domain_scores),
            evaluation_id,
        ),
    )
    db.commit()

    return {
        "evaluation_id": evaluation_id,
        "session_id": d["session_id"],
        "station_id": d["station_id"],
        "learner_name": d["learner_name"],
        "faculty_reviewer_name": faculty_reviewer_name,
        "faculty_notes": faculty_notes,
        "is_certified": bool(certified_flag),
        "certified_at": now if is_certified else None,
        "total_score": total_score,
        "percentage": percentage,
        "pass_status": pass_status,
        "critical_fail": bool(d["critical_fail"]),
        "critical_reasons": critical_reasons,
        "domain_scores": domain_scores,
        "examiner_feedback": d["examiner_feedback"],
    }


def get_educator_analytics(
    db: sqlite3.Connection,
    institution_id: str | None = None,
    strict_tenant: bool = False,
) -> dict[str, Any]:
    """Aggregate cohort OSCE and simulation analytics across students, domains, and specialties."""
    if strict_tenant and not institution_id:
        eval_rows = []
    elif institution_id:
        eval_rows = db.execute(
            """SELECT e.* FROM osce_evaluations e
               LEFT JOIN sessions s ON s.id = e.session_id
               WHERE COALESCE(e.institution_id, s.institution_id) = ?
               ORDER BY e.created_at DESC""",
            (institution_id,),
        ).fetchall()
    else:
        eval_rows = db.execute(
            "SELECT * FROM osce_evaluations ORDER BY created_at DESC"
        ).fetchall()

    total_evaluations = len(eval_rows)
    if total_evaluations == 0:
        return {
            "total_evaluations": 0,
            "total_learners": 0,
            "pass_rate_percentage": 0.0,
            "average_score": 0.0,
            "critical_fails_count": 0,
            "domain_competencies": [],
            "specialty_breakdown": [],
            "top_critical_errors": [],
            "student_roster": [],
        }

    evals = []
    for r in eval_rows:
        d = dict(r)
        d["critical_reasons"] = json.loads(d["critical_reasons_json"])
        d["domain_scores"] = json.loads(d["domain_scores_json"])
        evals.append(d)

    passed_count = sum(1 for e in evals if e["pass_status"] == "pass")
    pass_rate = round((passed_count / total_evaluations) * 100.0, 1)
    avg_score = round(sum(e["percentage"] for e in evals) / total_evaluations, 1)
    critical_fails = sum(1 for e in evals if e["critical_fail"])

    domain_accum: dict[str, dict[str, Any]] = {
        "communication": {"title": "Communication & Professionalism", "max": 20, "scores": []},
        "abcde_assessment": {"title": "Systematic ABCDE Physical Examination", "max": 25, "scores": []},
        "diagnostic_justification": {"title": "Targeted Investigations & Indication Justification", "max": 20, "scores": []},
        "acute_stabilization": {"title": "Acute Resuscitation & Patient Safety", "max": 20, "scores": []},
        "sbar_handover": {"title": "Structured SBAR Handover & Escalation", "max": 15, "scores": []},
    }

    for e in evals:
        for ds in e["domain_scores"]:
            did = ds["domain_id"]
            if did in domain_accum:
                domain_accum[did]["scores"].append(ds["score"])

    domain_competencies = []
    for did, data in domain_accum.items():
        scores = data["scores"]
        max_s = data["max"]
        if scores:
            avg_raw = sum(scores) / len(scores)
            avg_pct = round((avg_raw / max_s) * 100.0, 1)
            passing_students = sum(1 for s in scores if (s / max_s) >= 0.70)
            mastery_rate = round((passing_students / len(scores)) * 100.0, 1)
        else:
            avg_pct = 0.0
            mastery_rate = 0.0

        domain_competencies.append({
            "domain_id": did,
            "title": data["title"],
            "max_score": max_s,
            "average_percentage": avg_pct,
            "mastery_rate_percentage": mastery_rate,
            "status": "proficient" if avg_pct >= 75 else ("developing" if avg_pct >= 60 else "needs_intervention"),
        })

    stations = {s["station_id"]: s for s in get_osce_stations(db)}
    specialty_accum: dict[str, list[dict[str, Any]]] = {}
    for e in evals:
        st_info = stations.get(e["station_id"], {})
        spec = st_info.get("specialty", "General Medicine")
        specialty_accum.setdefault(spec, []).append(e)

    specialty_breakdown = []
    for spec, s_evals in specialty_accum.items():
        spec_total = len(s_evals)
        spec_pass = sum(1 for se in s_evals if se["pass_status"] == "pass")
        spec_avg = round(sum(se["percentage"] for se in s_evals) / spec_total, 1)
        specialty_breakdown.append({
            "specialty": spec,
            "evaluations_count": spec_total,
            "pass_rate_percentage": round((spec_pass / spec_total) * 100.0, 1),
            "average_score": spec_avg,
        })

    error_counts: dict[str, int] = {}
    for e in evals:
        for r in e.get("critical_reasons", []):
            error_counts[r] = error_counts.get(r, 0) + 1

    top_critical_errors = [
        {"reason": reason, "occurrences": count}
        for reason, count in sorted(error_counts.items(), key=lambda x: x[1], reverse=True)[:5]
    ]

    student_accum: dict[str, list[dict[str, Any]]] = {}
    for e in evals:
        name = e.get("learner_name") or "Unknown Student"
        student_accum.setdefault(name, []).append(e)

    student_roster = []
    for student_name, student_evals in student_accum.items():
        st_total = len(student_evals)
        st_pass = sum(1 for se in student_evals if se["pass_status"] == "pass")
        st_avg = round(sum(se["percentage"] for se in student_evals) / st_total, 1)
        st_crit = sum(1 for se in student_evals if se["critical_fail"])
        latest = student_evals[0]["created_at"]
        student_roster.append({
            "learner_name": student_name,
            "total_attempts": st_total,
            "passes": st_pass,
            "average_score": st_avg,
            "critical_fails": st_crit,
            "status": "proficient" if st_avg >= 75 and st_crit == 0 else ("at_risk" if st_crit > 0 or st_avg < 60 else "developing"),
            "latest_session": latest,
        })

    student_roster.sort(key=lambda s: s["average_score"], reverse=True)

    return {
        "total_evaluations": total_evaluations,
        "total_learners": len(student_accum),
        "pass_rate_percentage": pass_rate,
        "average_score": avg_score,
        "critical_fails_count": critical_fails,
        "domain_competencies": domain_competencies,
        "specialty_breakdown": specialty_breakdown,
        "top_critical_errors": top_critical_errors,
        "student_roster": student_roster,
    }


def get_session_replay(
    db: sqlite3.Connection,
    session_id: int,
    cases_dict: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Generate a chronological clinical encounter replay with physiological trends and stage milestones."""
    sess_row = db.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
    if not sess_row:
        raise ValueError(f"Session {session_id} not found.")

    case_id = sess_row["case_id"]
    learner_name = sess_row["learner"] or "Medical Student"
    started_at = sess_row["created_at"]
    events = encounter_ledger.get_events(db, session_id)

    case_def = (cases_dict or {}).get(case_id, {})
    patient_name = case_def.get("patient_name", f"Patient ({case_def.get('title', case_id)})")
    initial_vitals = case_def.get("vitals", {})

    evaluation = get_osce_evaluation_for_session(db, session_id)

    rx_orders = [dict(r) for r in db.execute("SELECT * FROM prescriptions WHERE session_id=? ORDER BY created_at", (session_id,)).fetchall()]
    handovers = [dict(r) for r in db.execute("SELECT * FROM clinical_handovers WHERE session_id=? ORDER BY created_at", (session_id,)).fetchall()]
    triage_rows = [dict(r) for r in db.execute("SELECT * FROM triage_records WHERE session_id=?", (session_id,)).fetchall()]

    timeline = []
    step_num = 1

    if triage_rows:
        tr = triage_rows[0]
        timeline.append({
            "step_number": step_num,
            "timestamp": tr["created_at"],
            "relative_seconds": 0,
            "relative_time_display": "+00:00",
            "category": "triage",
            "title": f"Triage Arrival: {tr['priority_level']}",
            "actor_name": tr.get("triaged_by", "Staff Nurse Amina"),
            "actor_role": "nurse",
            "headline": f"Patient arrived in Resus Bay. Priority: {tr['priority_level']} | NEWS2: {tr['news2_score']}",
            "details": {"chief_complaint": tr["chief_complaint"], "nursing_note": tr["nursing_note"], "news2": tr["news2_score"]},
            "vitals_snapshot": initial_vitals,
            "is_critical": tr["news2_score"] >= 7,
        })
        step_num += 1

    try:
        from datetime import datetime
        t0 = datetime.fromisoformat(started_at.replace("Z", "+00:00"))
    except Exception:
        t0 = None

    for ev in events:
        ev_type = ev.get("type", "")
        ev_at = ev.get("at", started_at)
        rel_secs = 0
        if t0 and ev_at:
            try:
                t_cur = datetime.fromisoformat(ev_at.replace("Z", "+00:00"))
                rel_secs = max(0, int((t_cur - t0).total_seconds()))
            except Exception:
                rel_secs = (step_num - 1) * 30
        else:
            rel_secs = (step_num - 1) * 30

        mins = rel_secs // 60
        secs = rel_secs % 60
        rel_display = f"+{mins:02d}:{secs:02d}"

        if ev_type == "chat":
            timeline.append({
                "step_number": step_num,
                "timestamp": ev_at,
                "relative_seconds": rel_secs,
                "relative_time_display": rel_display,
                "category": "communication",
                "title": "Clinical Dialogue / History Taking",
                "actor_name": learner_name,
                "actor_role": "medical_student",
                "headline": f"Candidate: \"{ev.get('student_message', '')}\"",
                "details": {
                    "student_message": ev.get("student_message", ""),
                    "patient_reply": ev.get("patient_reply", ""),
                },
                "vitals_snapshot": None,
                "is_critical": False,
            })
            step_num += 1

        elif ev_type in ("exam", "examine", "sim_examine"):
            key = ev.get("key") or ev.get("action") or "clinical_exam"
            finding = ev.get("finding") or "Exam completed."
            timeline.append({
                "step_number": step_num,
                "timestamp": ev_at,
                "relative_seconds": rel_secs,
                "relative_time_display": rel_display,
                "category": "examination",
                "title": f"Physical Examination: {key.replace('_', ' ').replace(':', ' - ').title()}",
                "actor_name": learner_name,
                "actor_role": "medical_student",
                "headline": f"Finding: {finding}",
                "details": {"action": key, "finding": finding},
                "vitals_snapshot": None,
                "is_critical": False,
            })
            step_num += 1

        elif ev_type == "investigation":
            t_id = ev.get("test_id", "")
            t_name = ev.get("test_name", t_id)
            res = ev.get("result", "")
            is_crit = bool(ev.get("is_critical", 0))
            timeline.append({
                "step_number": step_num,
                "timestamp": ev_at,
                "relative_seconds": rel_secs,
                "relative_time_display": rel_display,
                "category": "investigation",
                "title": f"Investigation Reported: {t_name}",
                "actor_name": "Laboratory / Imaging Service",
                "actor_role": "lab_scientist",
                "headline": f"Result: {res}",
                "details": {
                    "test_id": t_id,
                    "test_name": t_name,
                    "result": res,
                    "interpretation": ev.get("interpretation", ""),
                    "appropriate": ev.get("appropriate", True),
                    "is_critical": is_crit,
                },
                "vitals_snapshot": None,
                "is_critical": is_crit,
            })
            step_num += 1

        elif ev_type in ("intervene", "intervention", "sim_intervene"):
            action = ev.get("action") or ev.get("key") or ev.get("label") or "resuscitation_intervention"
            timeline.append({
                "step_number": step_num,
                "timestamp": ev_at,
                "relative_seconds": rel_secs,
                "relative_time_display": rel_display,
                "category": "intervention",
                "title": f"Bedside Resuscitation: {action.replace('_', ' ').title()}",
                "actor_name": learner_name,
                "actor_role": "medical_student",
                "headline": f"Action: {action.replace('_', ' ').title()}",
                "details": {"action": action},
                "vitals_snapshot": None,
                "is_critical": False,
            })
            step_num += 1

        elif ev_type == "sim_intervene_rejected":
            action = ev.get("key") or "intervention"
            timeline.append({
                "step_number": step_num,
                "timestamp": ev_at,
                "relative_seconds": rel_secs,
                "relative_time_display": rel_display,
                "category": "patient_safety",
                "title": f"Held Intervention: {action.replace('_', ' ').title()}",
                "actor_name": learner_name,
                "actor_role": "medical_student",
                "headline": ev.get("message") or f"Intervention '{action}' held by clinical safety rules.",
                "details": {
                    "action": action,
                    "code": ev.get("code"),
                    "rule_id": ev.get("rule_id"),
                    "allergies": ev.get("allergies", []),
                },
                "vitals_snapshot": None,
                "is_critical": True,
            })
            step_num += 1

        elif ev_type == "corrigendum":
            timeline.append({
                "step_number": step_num,
                "timestamp": ev_at,
                "relative_seconds": rel_secs,
                "relative_time_display": rel_display,
                "category": "documentation_corrigendum",
                "title": f"Event Corrigendum (amending seq #{ev.get('target_seq')})",
                "actor_name": learner_name,
                "actor_role": "medical_student",
                "headline": f"Reason: {ev.get('reason', '')}",
                "details": {
                    "corrigendum_of": ev.get("corrigendum_of"),
                    "target_seq": ev.get("target_seq"),
                    "reason": ev.get("reason"),
                    "corrected": ev.get("corrected"),
                },
                "vitals_snapshot": None,
                "is_critical": False,
            })
            step_num += 1

        elif ev_type == "patient_transfer":
            from_d = str(ev.get("sending_department", "resus")).upper()
            to_d = str(ev.get("receiving_department", "icu")).upper()
            timeline.append({
                "step_number": step_num,
                "timestamp": ev_at,
                "relative_seconds": rel_secs,
                "relative_time_display": rel_display,
                "category": "transfer",
                "title": f"Inter-Department Transfer: {from_d} -> {to_d}",
                "actor_name": learner_name,
                "actor_role": "medical_student",
                "headline": f"Reason: {ev.get('reason_for_transfer', '')} | Route: {' -> '.join(ev.get('transport_route', []))}",
                "details": {
                    "transfer_id": ev.get("transfer_id"),
                    "transfer_seq": ev.get("transfer_seq"),
                    "sending_department": ev.get("sending_department"),
                    "receiving_department": ev.get("receiving_department"),
                    "room_id": ev.get("room_id"),
                    "bed_id": ev.get("bed_id"),
                    "transport_route": ev.get("transport_route", []),
                    "handover_id": ev.get("handover_id"),
                },
                "vitals_snapshot": (ev.get("patient_status") or {}).get("vitals"),
                "is_critical": False,
            })
            step_num += 1

    for rx in rx_orders:
        timeline.append({
            "step_number": step_num,
            "timestamp": rx["created_at"],
            "relative_seconds": (step_num - 1) * 35,
            "relative_time_display": f"+{(step_num - 1) * 35 // 60:02d}:{(step_num - 1) * 35 % 60:02d}",
            "category": "medication",
            "title": f"eMAR Medication: {rx['medication_name']} ({rx['dose']} {rx['route']})",
            "actor_name": rx.get("administered_by") or "Staff Nurse Amina",
            "actor_role": "nurse",
            "headline": f"Status: {rx['status'].replace('_', ' ').title()} | Indication: {rx['indication']}",
            "details": {
                "med_id": rx["med_id"],
                "medication_name": rx["medication_name"],
                "dose": rx["dose"],
                "route": rx["route"],
                "status": rx["status"],
                "pharmacist_note": rx["pharmacist_note"],
                "safety_flags": json.loads(rx.get("safety_flags_json", "[]")),
            },
            "vitals_snapshot": None,
            "is_critical": rx["status"] == "blocked_contraindicated",
        })
        step_num += 1

    for ho in handovers:
        timeline.append({
            "step_number": step_num,
            "timestamp": ho["created_at"],
            "relative_seconds": (step_num - 1) * 40,
            "relative_time_display": f"+{(step_num - 1) * 40 // 60:02d}:{(step_num - 1) * 40 % 60:02d}",
            "category": "handover",
            "title": f"Structured SBAR Handover ({ho['from_department'].upper()} -> {ho['to_department'].upper()})",
            "actor_name": learner_name,
            "actor_role": "medical_student",
            "headline": f"Situation: {ho['situation']}",
            "details": {
                "recipient_role": ho["recipient_role"],
                "situation": ho["situation"],
                "background": ho["background"],
                "assessment": ho["assessment"],
                "recommendation": ho["recommendation"],
                "senior_response": ho["senior_response"],
                "disposition_action": ho["disposition_action"],
            },
            "vitals_snapshot": None,
            "is_critical": False,
        })
        step_num += 1

    timeline.sort(key=lambda x: (x["relative_seconds"], x["step_number"]))
    for idx, item in enumerate(timeline, 1):
        item["step_number"] = idx

    return {
        "session_id": session_id,
        "case_id": case_id,
        "learner_name": learner_name,
        "patient_name": patient_name,
        "started_at": started_at,
        "total_steps": len(timeline),
        "evaluation": evaluation,
        "timeline": timeline,
        "ledger_verification": encounter_ledger.verify_encounter_ledger(db, session_id),
    }


def get_student_portfolio(
    db: sqlite3.Connection,
    learner_name: str | None = None,
    *,
    owner_user_id: str | None = None,
    institution_id: str | None = None,
) -> dict[str, Any]:
    """Retrieve personal OSCE learning analytics, competency radar profile, and targeted remediation for a student."""
    clauses: list[str] = []
    params: list[Any] = []
    if institution_id is not None:
        clauses.append("COALESCE(e.institution_id, s.institution_id) = ?")
        params.append(institution_id)
    if owner_user_id is not None:
        clauses.append("COALESCE(e.owner_user_id, s.owner_user_id) = ?")
        params.append(owner_user_id)
    elif learner_name:
        clauses.append("lower(e.learner_name) = lower(?)")
        params.append(learner_name)
    else:
        return {
            "learner_name": learner_name or "Student",
            "total_osce_encounters": 0,
            "passes": 0,
            "pass_rate_percentage": 0.0,
            "average_score_percentage": 0.0,
            "radar_profile": [],
            "recent_evaluations": [],
            "remediation_topics": [],
        }

    where = "WHERE " + " AND ".join(clauses)
    eval_rows = db.execute(
        f"""SELECT e.* FROM osce_evaluations e
            LEFT JOIN sessions s ON s.id = e.session_id
            {where}
            ORDER BY e.created_at DESC""",
        params,
    ).fetchall()
    resolved_display_name = learner_name or (eval_rows[0]["learner_name"] if eval_rows else "Student")

    evals = []
    for r in eval_rows:
        d = dict(r)
        d["critical_reasons"] = json.loads(d["critical_reasons_json"])
        d["domain_scores"] = json.loads(d["domain_scores_json"])
        evals.append(d)

    total_encounters = len(evals)
    passes = sum(1 for e in evals if e["pass_status"] == "pass")
    pass_rate = round((passes / total_encounters) * 100.0, 1) if total_encounters > 0 else 0.0
    avg_score = round(sum(e["percentage"] for e in evals) / total_encounters, 1) if total_encounters > 0 else 0.0

    domain_map: dict[str, dict[str, Any]] = {
        "communication": {"title": "Communication & Professionalism", "scores": [], "max": 20},
        "abcde_assessment": {"title": "Systematic ABCDE Physical Examination", "scores": [], "max": 25},
        "diagnostic_justification": {"title": "Targeted Investigations & Indication Justification", "scores": [], "max": 20},
        "acute_stabilization": {"title": "Acute Resuscitation & Patient Safety", "scores": [], "max": 20},
        "sbar_handover": {"title": "Structured SBAR Handover & Escalation", "scores": [], "max": 15},
    }

    for e in evals:
        for ds in e["domain_scores"]:
            did = ds["domain_id"]
            if did in domain_map:
                domain_map[did]["scores"].append(ds["score"])

    radar_profile = []
    remediation_topics = []

    for did, dinfo in domain_map.items():
        scores = dinfo["scores"]
        max_s = dinfo["max"]
        if scores:
            avg_pct = round((sum(scores) / len(scores) / max_s) * 100.0, 1)
        else:
            avg_pct = 0.0

        status = "proficient" if avg_pct >= 75 else ("developing" if avg_pct >= 60 else "needs_practice")
        radar_profile.append({
            "domain_id": did,
            "title": dinfo["title"],
            "score_percentage": avg_pct,
            "status": status,
        })

        if avg_pct < 70:
            remediation_topics.append({
                "domain_id": did,
                "title": dinfo["title"],
                "recommendation": f"Focus on {dinfo['title']}. Practice structured checklist protocols before entering timed OSCE stations.",
            })

    return {
        "learner_name": resolved_display_name,
        "total_osce_encounters": total_encounters,
        "passes": passes,
        "pass_rate_percentage": pass_rate,
        "average_score_percentage": avg_score,
        "radar_profile": radar_profile,
        "recent_evaluations": evals[:10],
        "remediation_topics": remediation_topics,
    }
