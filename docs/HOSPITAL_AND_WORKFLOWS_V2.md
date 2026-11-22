# Hospital and Workflows v2.0 Architecture & Operational Guide

## 1. Architectural Scope and Mission
Bestie Virtual Teaching Hospital is modeled as a connected 23-department clinical graph (Part VII Section 9). Patients move between clinical, diagnostic, surgical, and inpatient care environments along verified topological corridors without loss of clinical continuity, physiological state, active interventions, or eMAR history.

All inter-departmental transfers, diagnostic queuing, pharmacist verifications, and equipment interactions are strictly governed by deterministic safety gates, institutional role-based access control (RBAC), and an append-only cryptographic event ledger.

---

## 2. Connected 23-Department Hospital Topology

### 2.1 Complete Department Roster
The virtual teaching hospital encompasses 23 interconnected clinical and administrative zones:
1. `entrance_reception` — Main Entrance & Central Registration Desk
2. `waiting_area` — Outpatient & Emergency Waiting Area
3. `triage` — Emergency Triage & Initial Assessment Suite
4. `consultation` — Outpatient Doctor Consultation Rooms
5. `examination` — Clinical Examination & Minor Procedure Suites
6. `emergency` — Acute Emergency Department Bay
7. `resus` — Resuscitation Bay (High-Acuity Level 1 Trauma/Arrest)
8. `nurses_station` — Central Departmental Nursing Hub
9. `inpatient_ward` — General Inpatient Medical-Surgical Ward
10. `internal_medicine` — Acute Medical Admission Unit
11. `icu` — Intensive Care Unit (Level 3 Critical Care)
12. `operating_theatre` — Main Operating Theatres & Sterile Field
13. `recovery` — Post-Anaesthesia Care Unit (PACU)
14. `laboratory` — Clinical Pathology, Haematology & Microbiology Lab
15. `radiology` — Diagnostic Imaging, CT & Digital Radiography Suite
16. `pharmacy` — Central Inpatient & Discharge Pharmacy
17. `maternity` — Labour, Delivery & High-Risk Obstetric Ward
18. `paediatrics` — Paediatric Acute Care Unit
19. `neonatal` — Neonatal Intensive Care Unit (NICU)
20. `surgery` — Surgical Pre-Op & General Inpatient Surgery
21. `physiotherapy` — Rehabilitation & Physical Therapy Suite
22. `staff_area` — Clinical Breakroom & Multi-Disciplinary Handover Room
23. `corridor_main` — Central Hospital Circulation & Transit Spine

### 2.2 Shortest Path BFS Route Calculation
Transfers between any two departments calculate the optimal transit route across the graph using breadth-first search (`calculate_transport_route`). Transit times and intermediate corridor hops are recorded in the transfer metadata.

---

## 3. Clinical Transport Safety Gates

Patient transport between hospital departments is guarded by three mandatory safety gates:

### Gate 1: Initial Assessment & Triage Gate
- **Rule:** Blocks patient transfer before any initial triage or clinical assessment event (`triage`, `chat`, `sim_examine`, `sim_intervene`, `investigation`, `prescription`, `clinical_note`).
- **Enforcement:** HTTP 422 with `INVALID TRANSFER BLOCKED: Perform initial triage or clinical assessment before transferring the patient between departments.`

### Gate 2: Severe Hypoxaemia Transport Gate
- **Rule:** Blocks moving a critically hypoxaemic patient ($\text{SpO}_2 < 90\%$) without active supplemental oxygen to diagnostic or non-resuscitation areas (`radiology`, `laboratory`, `consultation`, `waiting_area`, `entrance_reception`).
- **Enforcement:** HTTP 422 with `UNSAFE PATIENT TRANSPORT BLOCKED: Patient is critically hypoxaemic (SpO2 {spo2}%) without supplemental oxygen. Stabilize oxygenation before transporting to '{name}'.`

### Gate 3: Inpatient & Critical Care SBAR Handover Gate
- **Rule:** Transfers into inpatient wards, surgical units, obstetrics, paediatrics, or critical care (`inpatient_ward`, `internal_medicine`, `icu`, `operating_theatre`, `maternity`, `paediatrics`, `neonatal`, `surgery`) require a formal structured SBAR handover record (Situation, Background, Assessment, Recommendation) submitted either inline (`sbar` dictionary) or via a linked `handover_id`.
- **Enforcement:** HTTP 422 with `HANDOVER REQUIRED FOR INPATIENT/CRITICAL TRANSFER: Transferring to '{name}' requires a structured SBAR handover ('sbar' or 'handover_id').`

---

## 4. Multi-Disciplinary Worklists and Diagnostic Queues

### 4.1 Specialist Diagnostic Queue (`GET /api/hospital/queue/investigations`)
- Role-isolated diagnostic worklist.
- **Biomedical Scientists (`lab_scientist`)**: Process specimens (`specimen_received`, `in_analysis`, `reported`) and attach clinical interpretations and critical value flags (`POST /api/hospital/queue/investigations/{order_id}/process`).
- **Consultant Radiologists (`radiologist`)**: Report digital X-rays, CT scans, and bedside ultrasound studies with structured radiology findings.

### 4.2 Clinical Pharmacy Verification Queue (`GET /api/hospital/queue/prescriptions`)
- Pharmacist worklist for reviewing inpatient medication orders.
- **Pharmacists (`pharmacist`)**: Validate drug, dose, route, renal adjustment, pregnancy category, and cross-reactivity flags (`POST /api/hospital/queue/prescriptions/{prescription_id}/verify`) with `verify` or `hold` actions and mandatory clinical notes.
- **Two-Step eMAR Administration:** Prescriptions held or blocked by clinical rules cannot be administered on the Electronic Medication Administration Record (`POST /api/sessions/{sid}/prescriptions/{id}/administer`).

---

## 5. Bedside Clinical Equipment and Immersive VR Binding

### 5.1 12-Lead Diagnostic ECG (`Ecg12LeadModal.jsx`)
- Integrated with `adapter.acquireEcg(leadMode)`.
- Returns quantitative rhythm analysis, heart rate, axis, interval measurements (PR, QRS, QTc), ST-segment status, and diagnostic interpretation.
- Automatically records a `device_ecg_12_lead` event into the immutable ledger.

### 5.2 Arterial Blood Gas Analyzer (`AbgModal.jsx`)
- Integrated with `adapter.analyzeAbg(sampleType)`.
- Calculates pH, $\text{PaCO}_2$, $\text{PaO}_2$, $\text{HCO}_3^-$, base excess, lactate, and $\text{PaO}_2 / \text{FiO}_2$ ratio using physiological principles (Henderson-Hasselbalch equation and alveolar gas equation).
- Automatically records a `device_abg_panel` event into the immutable ledger.

### 5.3 Biphasic Defibrillator & ALS Pacemaker (`DefibrillatorModal.jsx`)
- Integrated with `adapter.useDefibrillator(action, energyJoules, synchronized)`.
- **ALS Safety Gate:** Shocks attempted on conscious or perfusing non-shockable rhythms (e.g. Sinus Tachycardia) are blocked with HTTP 409 (`ALS Safety Block`), preventing iatrogenic patient harm.
- On shockable arrest rhythms (VF / pulseless VT), shocks convert to ROSC (Return of Spontaneous Circulation) and trigger 2-minute CPR monitoring cycles.
- Automatically records `device_defibrillator` events into the immutable ledger.

### 5.4 Bedside Procedural Skills (`BedsideProcedureModal.jsx`)
- Integrated with `adapter.intervene(actionKey)`.
- Validates OSCE gold standard checklists for IV cannulation, BVM ventilation, and 12-lead ECG lead placement with audio feedback and clinical staff verbal confirmations.

---

## 6. Verification and Auditability
- **Backend Tests:** Comprehensive integration suite in [test_hospital_workflows_p5.py](file:///c:/Users/ephre/OneDrive/Bestie-clinical%20Sim/bestie-clinical-sim/tests/test_hospital_workflows_p5.py).
- **Frontend Unit Tests:** Adapter test coverage in [adapter.test.js](file:///c:/Users/ephre/OneDrive/Bestie-clinical%20Sim/bestie-clinical-sim/src/vr/clinical/adapter.test.js).
- **Audit Logging:** Every department transfer, diagnostic report, prescription verification, and equipment action writes an immutable audit record with cryptographic hash chaining in `encounter_events` and `audit_events`.
