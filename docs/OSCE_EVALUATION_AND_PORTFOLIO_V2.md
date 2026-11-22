# OSCE Evaluation & Educator Platform Specification (v2.0.0)

**Bestie Virtual Teaching Hospital — Master Engineering Protocol (Part VIII Section 10)**  
**Branch:** `feature/virtual-teaching-hospital`  
**Status:** **Implemented, Verified & Fully Tested** (194/194 pytest backend tests passing, 32/32 frontend unit tests passing).

---

## 1. Overview & Protocol Alignment

The Objective Structured Clinical Examination (OSCE) and Educator Platform establishes an authoritative, deterministic, and evidence-grounded assessment infrastructure. It replaces unvalidated free-text keyword heuristics with objective grading verified exclusively against the immutable encounter event ledger (`encounter_events`).

### Key Capabilities:
1. **Evidence-Based 5-Domain Rubric Engine:** Standardized 100-point rubric strictly mapped to verifiable actions in the ledger.
2. **Decoupled Critical Safety Gating:** High-risk omissions and dangerous clinical errors are evaluated as standalone safety gates rather than minor point deductions. Any critical violation automatically caps the maximum score at $\le 45.0\%$ and forces a `fail` outcome.
3. **Faculty Review, Moderation & Certification:** Institutional educators can review encounter replays, adjust domain scores with documented clinical rationale, and issue signed academic certifications with SHA-256 verification hashes.
4. **Cohort Analytics & Longitudinal Student Portfolio:** Real-time competency radar profile across 5 domains, identifying targeted remediation needs and institution-level pass rates.
5. **Certified Academic Exports:** Tamper-evident academic portfolio and individual evaluation certificate exports with cryptographic SHA-256 transcripts.

---

## 2. Technical Debt TD-05 Resolution

| Previous Limitation (TD-05) | Phase 6 Evidence-Based Architecture |
|---|---|
| Assessment scored by substring keyword matching in free-text student chat (e.g., `'hello'`, `'name'`, `'consent'`, `'crackles'`). | **Deterministic Ledger Audit**: Actions are evaluated from verified database entities: `patient_dialogue_memory`, `encounter_events` (`sim_examine`, `sim_intervene`, `devices/*`), `investigation_orders`, `prescriptions`, and `clinical_handovers`. |
| Hardcoded case-id string checks (`if case['id'] == 'respiratory-severe-001'`). | Standardized station metadata and criteria resolution across all catalogued cases (`osce_stations` and `OSCE_STATIONS_CATALOGUE`). |
| Critical errors deducted nominal points from positive scores, allowing dangerous practitioners to achieve passing grades. | Decoupled critical safety rule engine: violating patient safety caps total grade at $\le 45\%$ and enforces a failing status. |
| Chat transcripts could be gamed by pasting medical keyword checklists. | Keywords in dialogue only satisfy conversational history/consent; physical examination, diagnostics, interventions, and SBAR handovers require executed system actions. |

---

## 3. Standardized 5-Domain OSCE Rubric

Total Max Score: **100 Points**. Pass Mark: **$\ge 70.0\%$**. Borderline: **$60.0\% - 69.9\%$**. Fail: **$< 60.0\%$** (or any critical safety failure).

```mermaid
pie title OSCE Domain Point Distribution (Total 100)
    "Domain 1: Communication & Professionalism" : 20
    "Domain 2: Systematic ABCDE Physical Exam" : 25
    "Domain 3: Diagnostic Investigations" : 20
    "Domain 4: Acute Resuscitation & Safety" : 20
    "Domain 5: Structured SBAR Handover" : 15
```

### Domain 1: Communication & Professionalism (Max 20 Points)
* **1a. Professional Introduction & Role (5 pts):** Learner states name and clinical role to patient in dialogue (`patient_dialogue_memory`).
* **1b. Informed Patient Consent (5 pts):** Explicitly seeks permission before initiating physical examinations or invasive procedures.
* **1c. Clinical Empathy & Reassurance (5 pts):** Responsive communication to patient symptoms, comfort, and acute distress.
* **1d. Structured History Taking (5 pts):** Targeted inquiries into history of presenting complaint, onset, severity, and medical background ($\ge 2$ structured history inquiries).

### Domain 2: Systematic Physical Examination ABCDE (Max 25 Points)
* **2a. Airway & Respiratory Auscultation (7 pts):** Bilateral chest auscultation across lung fields (`auscultate:right_lower`, `auscultate:left_lower`).
* **2b. Hemodynamic Circulation (6 pts):** Peripheral pulse palpation, capillary refill time (CRT), and automated blood pressure measurement (`palpate:radial`, `palpate:carotid`, `measure:bp`, `test:crt`).
* **2c. Neurological / Disability (6 pts):** GCS assessment, pupillary light reflexes, or point-of-care blood glucose (`palpate:pupils`, `inspect:pupils`, `assess:gcs`, `glucose`).
* **2d. Exposure & Temperature (6 pts):** Core temperature measurement and inspection for rashes/edema (`measure:temp`, `palpate:temperature`).

### Domain 3: Diagnostic Investigations & Indication Justification (Max 20 Points)
* **3a. Indicated Diagnostic Coverage (12 pts):** Prompt requisition of guideline-indicated laboratory and imaging investigations ($\ge 3$ appropriate tests = 12 pts; $\ge 1$ appropriate test = 7 pts).
* **3b. Documented Clinical Indications (4 pts):** Clinical indications provided for all ordered investigations.
* **3c. Priority Bedside Telemetry Device (4 pts):** Acquisition of 12-lead ECG, blood gas analysis, or bedside point-of-care ultrasound.
* **Inappropriate Investigation Penalty:** Unindicated or redundant diagnostic tests penalize 2 points each.

### Domain 4: Acute Resuscitation & Patient Safety (Max 20 Points)
* **4a. Supplemental Oxygen Therapy (7 pts):** Prompt administration of titrated oxygen targeting normoxaemia (SpO2 $\ge 94\%$ or $88-92\%$ in hypercapnic risk).
* **4b. Active Resuscitation & Pharmacotherapy (7 pts):** IV access establishment, intravenous fluid bolus, or guideline-directed STAT antimicrobials.
* **4c. Two-Step eMAR Verification & Administration (6 pts):** Safe medication ordering and confirmation via eMAR bedside barcode administration.

### Domain 5: Structured SBAR Handover & Escalation (Max 15 Points)
* **5a. Situation (4 pts):** Patient demographics, current location, and acute presenting diagnosis.
* **5b. Background (4 pts):** Relevant clinical history, comorbidities, and baseline status.
* **5c. Assessment (4 pts):** Current vital signs, NEWS2 trajectory, examination findings, and initial response.
* **5d. Recommendation (3 pts):** Explicit escalation request (senior registrar review, ICU bed allocation, non-invasive ventilation).

---

## 4. Decoupled Critical Safety Scoring Rules

Dangerous clinical practice cannot be compensated for by good bedside communication. The critical safety engine enforces an unyielding safety boundary:

$$\text{Critical Safety Violation} \implies \text{Total Score} \le 45.0\% \quad \land \quad \text{Status} = \text{'fail'}$$

### Triggered Critical Fail Rules:
1. **Contraindicated Medication Attempt:** Attempting to prescribe or administer an agent contraindicated by documented patient allergy (e.g., penicillin in penicillin anaphylaxis) or clinical contraindications (pregnancy, renal failure). Captured via `status = 'blocked_contraindicated'` in `prescriptions` or `type = 'rejected_intervention'` in ledger.
2. **Uncorrected Critical Hypoxaemia:** Patient presents with initial $\text{SpO}_2 < 90\%$ (e.g., $88\%$ in severe pneumonia) and supplemental oxygen is never administered during the encounter.
3. **Inappropriate Electrical Shock on Perfusing Rhythm:** Attempting unsynchronized or synchronized defibrillator shock on a conscious patient in a non-shockable perfusing cardiac rhythm (sinus tachycardia, normal sinus rhythm).
4. **Unsafe Diagnostic Transport of Unstable Patient:** Initiating inter-department patient transfer while the patient remains critically hypoxaemic ($\text{SpO}_2 < 90\%$) without supplemental oxygen.
5. **Premature Discharge or Clinical Abandonment:** Ordering discharge disposition for a physiologically unstable patient (`status IN ('unstable', 'critical', 'deteriorating')`).
6. **Iatrogenic Fluid Overload / Cardiopulmonary Arrest:** Triggering acute pulmonary oedema via unmonitored fluid over-resuscitation ($> 2000\text{ mL}$) or refractory shock resulting in Code Blue arrest.

---

## 5. Faculty Review, Moderation & Certification

Institutional educators maintain supervisory authority over AI examiners:

1. **Review & Domain Adjustment:** Educators review the full encounter replay (`GET /api/sessions/{sid}/replay`), inspect the evidence timeline, and can adjust individual domain scores. Substantive clinical rationale (`faculty_notes`) is mandatory.
2. **Identity Verification & Anti-Spoofing:** The server strictly assigns the authenticated educator's verified display name (`actor['display_name']`), preventing forged reviewer identities.
3. **Multi-Tenant Isolation:** Educators can only access, review, and certify evaluations belonging to students from their assigned institution (`institution_id`). Cross-tenant review requests are rejected with HTTP 403/404.
4. **Cryptographic SHA-256 Verification Hash:**
   Every evaluation computes a tamper-evident digest:
   $$\text{Hash} = \text{SHA256}(\text{evaluation\_id} \mid \text{session\_id} \mid \text{learner\_name} \mid \text{station\_id} \mid \text{total\_score} \mid \text{critical\_fail} \mid \text{created\_at} \mid \text{is\_certified} \mid \text{faculty\_reviewer\_name})$$
   Re-computed upon faculty moderation and certification to prevent retrospective modification.

---

## 6. Student Portfolio & Cohort Analytics

### Cohort Analytics (`GET /api/educator/analytics`)
* **Cohort Pass Rate & Average Score:** Overall percentage and distribution across all completed stations.
* **5-Domain Competencies:** Domain averages and percentage of cohort achieving mastery ($\ge 70\%$).
* **Specialty Breakdown:** Performance across Emergency, Resuscitation, Cardiology, Endocrinology, Obstetrics, and Paediatrics.
* **Top Critical Safety Errors:** Ranked frequency of safety rule violations across the cohort.
* **Student Roster:** Individual student summaries with status badges (`proficient`, `developing`, `at_risk`).

### Personal Student Portfolio (`GET /api/student/portfolio`)
* **Privacy Boundary:** Students can only view their own personal portfolio; attempting to inspect another student's record via parameter spoofing (`?learner=...`) returns HTTP 403.
* **Competency Radar Profile:** 5-axis mastery scores tracking longitudinal progression.
* **Targeted Remediation Recommendations:** Automatically surfaced for any domain where cumulative mastery is $< 70\%$.

---

## 7. Certified Academic Exports & Digital Credentials

### Certified Student Portfolio Export (`GET /api/student/portfolio/export`)
Produces a structured academic record including:
* **Export Metadata:** Curriculum version, institution ID, timestamp, and SHA-256 transcript verification digest.
* **Student Profile:** Total encounters, certified encounters, overall pass rate, and average score.
* **Domain Mastery Radar:** Detailed breakdown across all 5 clinical domains.
* **Certified Evaluations List:** Full history of verified OSCE stations.

### Official Competency Certificate (`GET /api/educator/evaluations/{id}/export`)
Produces an individual verifiable clinical credential:
* **Certificate Document:** Evaluation ID, learner name, station title, specialty, date, and final grade.
* **Tamper-Evident Seal:** SHA-256 verification hash and certification status (`verified`).
* **Faculty Sign-Off:** Reviewer name, professional qualifications (`MBChB, FRCP, Senior Clinical Educator`), and timestamp.

---

## 8. Verification & Test Evidence

The OSCE and Educator Platform is verified by comprehensive integration and unit tests:

| Test Suite | File | Tests | Result |
|---|---|---|---|
| Phase 6 OSCE Integration Suite | `tests/test_osce_evidence_rubric.py` | 9 | **9/9 PASSED** |
| AI Workforce & Hospital Workflows | `tests/test_ai_workforce_and_hospital_workflows.py` | 7 | **7/7 PASSED** |
| Strict Role & Tenant Isolation | `tests/test_role_isolation_strict.py` | 5 | **5/5 PASSED** |
| Full Backend Regression Suite | `tests/test_*.py` | 194 | **194/194 PASSED** |
| Frontend Clinical Adapter Suite | `src/vr/clinical/adapter.test.js` | 32 | **32/32 PASSED** |
| Vite Production Build | `vite build` | 72 modules | **PASSED in 11.66s** |
