# Bestie Clinical Sim — Clinical Content Provenance & Faculty Review Register (v2.0)

> **Review Status:** **NOT REVIEWED — PENDING QUALIFIED CLINICAL FACULTY SIGN-OFF**  
> Reconciled with `docs/CLINICAL_FACULTY_VALIDATION_PACK.md` and `docs/PRODUCTION_RELEASE_GATE.md`.  
> Earlier drafts of this document contained placeholder reviewer attributions and a factual mismatch on `malaria-001`. Those unverified sign-off entries have been removed so this register truthfully matches the codebase and fail-closed release gates.

---

## 1. Governance Framework & Scope

1. **Synthetic Content Exclusivity:** All built-in cases (`backend/cases/*.json`) use fictional patient personas, synthetic vitals, and illustrative schematics. No real patient records or Protected Health Information (PHI) are stored.
2. **Separation of Duties Enforced in Code:** `backend/case_lifecycle.py` enforces that case authors cannot review or approve their own drafts (`CasePermissionError`).
3. **Automated Linting ≠ Clinical Validation:** Deterministic schema, medication, allergy, and physiological checks (`backend/generator/medical_linter.py` and `backend/clinical_rules.py`) catch structural contradictions automatically, but **do not substitute for qualified clinician review** against current Rwanda Ministry of Health (MoH) and WHO clinical guidelines.
4. **Multilingual Review Gate:** Kinyarwanda (`rw`) and French (`fr`) patient-dialogue packs are explicitly tagged `draft_pending_native_clinical_review` until reviewed and signed off by native clinical educators.
5. **Formative Boundary:** All automated scores and OSCE feedback remain strictly formative and unvalidated for high-stakes progression or licensing.

---

## 2. Clinical Case Inventory & Review Status (Verified Against `backend/cases/*.json`)

| Case ID | Title & Specialty | Actual Patient Profile in JSON | Documented Allergies / Key Safety Focus | Faculty Review Status |
| :--- | :--- | :--- | :--- | :--- |
| `respiratory-severe-001` *(Flagship Joint Programme)* | Severe respiratory presentation (Emergency / Internal Medicine) | 48-year-old adult man (`Temp 39.1 °C`, `HR 124`, `RR 32`, `BP 92/58`, `SpO2 88%` room air) | Documented Penicillin allergy; hypoxaemia stabilization, blood cultures, sepsis bundle, senior escalation | **NOT REVIEWED** — Clinician-ready Gate 1 pack prepared at `docs/GATE1_RESPIRATORY_FACULTY_REVIEW_PACK.md` (`v1.1.0`, SHA-256 `1cc6a1fe...66b9`) |
| `malaria-001` | Fever and chills — Uncomplicated malaria (Internal Medicine / Infectious Diseases) | 24-year-old adult woman (`Temp 38.9 °C`, `HR 108`, `RR 20`, `BP 108/68`, `SpO2 98%` room air; alert, no danger signs) | NKDA; malaria RDT/microscopy, danger-sign exclusion, uncomplicated ACT guidance *(corrected from prior erroneous pediatric description)* | **NOT REVIEWED** |
| `burn-001` | Burn injury with potential inhalation injury (Emergency / Surgery) | Adult man | Airway/inhalation injury assessment, fluid resuscitation, referral | **NOT REVIEWED** |
| `trauma-001` | Road traffic trauma (Emergency / Trauma Surgery) | Adult woman | ATLS primary survey, haemorrhagic shock, eFAST, balanced resuscitation | **NOT REVIEWED** |
| `pregnancy-001` | Pregnancy with severe headache / pre-eclampsia (Obstetrics) | Pregnant woman, 32 weeks gestation | Severe hypertension control, MgSO4 prophylaxis, teratogen avoidance | **NOT REVIEWED** |
| `pediatric-001` | Child with fever and fast breathing (Pediatrics) | 3-year-old child accompanied by caregiver | Pediatric danger signs, weight-based dosing, IMCI stabilization | **NOT REVIEWED** |
| `acs-stemi-001` | Acute Coronary Syndrome — STEMI (Cardiology / Emergency) | Adult patient | Rapid 12-lead ECG, antiplatelet safety, reperfusion pathway | **NOT REVIEWED** |
| `dka-001` | Diabetic Ketoacidosis (Internal Medicine / Endocrine) | Adult patient | Fluid resuscitation before insulin, potassium monitoring, ketone clearance | **NOT REVIEWED** |
| `peds-dehydration-001` | Pediatric severe dehydration (Pediatrics) | 14-month-old child accompanied by caregiver | Weight-based rehydration, hypoglycaemia screening | **NOT REVIEWED** |
| `pph-001` | Postpartum haemorrhage (Obstetrics) | 31-year-old postpartum woman | Uterotonic protocol, TXA, obstetric emergency escalation | **NOT REVIEWED** |
| `surgical-abdomen-001` | Acute surgical abdomen (General Surgery) | 26-year-old adult patient | Early surgical review, sepsis stabilization, analgesia & imaging selection | **NOT REVIEWED** |
| `sepsis-urosepsis-001` | Urosepsis (Internal Medicine / Geriatrics) | 68-year-old adult woman | Hour-1 sepsis bundle, renal-safe antimicrobial selection, escalation | **NOT REVIEWED** |

---

## 3. Required Faculty Sign-Off Procedure (Gate 1 Blocker)

Before any case above is used with real university cohorts, record signed approvals in `docs/CLINICAL_FACULTY_VALIDATION_PACK.md` capturing:
1. Reviewer full name, clinical qualification, institutional affiliation, and conflict-of-interest declaration (`reviewer != author`).
2. Exact case ID, version string, and SHA-256 `content_hash` from `case_versions`.
3. Specific current Rwanda MoH / WHO / institutional clinical guideline citations verified line-by-line against vitals, labs, medications, critical errors, and referral triggers.
4. Explicit approval conditions (e.g., supervised formative use only) and review expiry date.
