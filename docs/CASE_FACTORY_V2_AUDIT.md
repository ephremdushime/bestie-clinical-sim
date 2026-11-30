# Case Factory Architecture & Governance Audit
**Bestie Virtual Teaching Hospital — Engineering Milestone Report**
*System Document: CF2-AUD-001*

---

## Executive Summary
This architectural audit reviews the existing case generation, simulation schemas, and governance controls across `backend/generator/compiler.py`, `backend/generator/medical_linter.py`, `backend/generator/archetypes/`, `backend/cases/`, `backend/scenarios/`, `backend/case_lifecycle.py`, and `backend/main.py`.

The platform currently supports 12 curated benchmark clinical cases and matching scenarios across adult internal medicine, obstetrics, pediatrics, trauma, and emergency resuscitation. However, expanding the catalog toward a scalable library of approximately 1,000 clinically coherent simulation cases requires a canonical separation of blueprints, variants, simulation configurations, and evidence bundles, accompanied by deterministic generation, expanded clinical constraints, and multi-tier institutional governance.

---

## 1. Existing Case Schema
Curated and drafted cases are defined in `backend/cases/*.json` and stored in `case_drafts.payload` and `clinical_cases.payload_json`:
- **Identifiers & Metadata:**
  - `id` (string, unique slug e.g. `respiratory-severe-001`)
  - `version` (string, semver e.g. `1.1.0`)
  - `title` (string, descriptive title)
  - `specialty` (string, medical/surgical specialty)
  - `level` (string, target learner tier e.g. `Clinical-year student`)
- **Patient Presentation & Demographics:**
  - `age` (integer)
  - `sex` (string, e.g. `adult man`, `adult woman`, `pregnant woman, 30 weeks`)
  - `appearance` (string, visual and demeanor description)
  - `opening` (string, primary chief complaint dialogue spoken to the learner)
  - `allergies` (optional string, e.g. `Penicillin`)
- **Clinical Facts & Dialogue Graph:**
  - `diagnosis` (string, hidden true diagnosis)
  - `vitals` (key-value dictionary with formatted strings: `Temperature`, `Pulse`, `Respiratory rate`, `Blood pressure`, `SpO₂`)
  - `facts` (dictionary of contextual medical information: `onset`, `symptoms`, `history`, `risk`, `exam`)
- **Investigations:**
  - `investigations` (dictionary mapping test IDs to test descriptors: `name`, `result`, `interpretation`, `appropriate` [boolean], `why`)
- **Educational Assessment Objectives:**
  - `expected_differentials` (list of plausible differentials)
  - `expected_actions` (list of recommended clinical interventions)
  - `critical_errors` (list of patient safety failure actions)

---

## 2. Existing Simulation Schema
Physiological simulation scenarios reside in `backend/scenarios/*.json`:
- **Scenario Metadata:**
  - `scenario_id` (string e.g. `respiratory-severe-001-sim`)
  - `case_id` (string referencing case `id`)
  - `review_status` (string, review attestation notice)
- **Patient Baseline & Allergies:**
  - `patient.allergies` (array of structured allergy objects: `substance`, `classes`, `reaction`, `source`, `review_status`)
  - `action_minutes` (turn duration weights: `chat`, `investigation`, `examine`, `intervene`)
  - `baseline` (numerical vital signs: `spo2`, `rr`, `hr`, `sbp`, `dbp`, `temp`)
- **Physiological Deterioration & Dynamics:**
  - `deterioration` (ordered stages: `stage`, `at_minute`, `label`, numerical vital sign deltas)
- **Intervention Response Matrix:**
  - `interventions` (dictionary of clinical actions: `label`, `response_by_stage` mapping, `effects` with numerical deltas like `sbp_delta`, `dbp_delta`, `hr_delta`, `temp_delta`, and `allergy_sensitive_classes`)
- **Physical Examination Findings:**
  - `findings` (dictionary of physical signs keyed by clinical action keys: `inspect:general`, `inspect:respiratory_effort`, `palpate:radial`, `palpate:temperature`, `palpate:pupils`, `auscultate:right_lower`, `auscultate:left_lower`, etc.)
  - `measures` (vital measurement name mappings)

---

## 3. Relationship Between Cases and Scenarios
Cases and scenarios operate in a strict 1-to-1 operational pairing:
- The **Case** governs the clinical cognition layer: standardized patient dialogue memory, history responses, physical appearance descriptions, investigation orders, laboratory reports, and assessment rubrics.
- The **Scenario** governs the physical and physiological engine: time-series numerical baseline vitals, deterioration timelines, hemodynamic responses to pharmacotherapy and fluids, physical exam findings upon auscultation/palpation, and allergy sensitivity triggers.
- **Critical Architectural Gap Identified:** The existing procedural generator (`compiler.py`) and AI drafter (`/api/educator/case-draft`) only produce the Case document, omitting the matching Scenario configuration. As a result, procedurally generated or drafted cases cannot be simulated realistically in the 3D/WebXR bay or bedside monitor without falling back to unconfigured generic defaults.

---

## 4. Generation Pathways
Two generation pathways currently exist:
1. **Procedural Compiler (`backend/generator/compiler.py`):**
   - Ingests predefined archetypes (`backend/generator/archetypes/*.json`).
   - Applies static phenotype profiles (`black-male`, `white-male`, `black-female`, `white-female`).
   - Modulates vitals and adds extra history for 3 comorbidity toggles (`diabetes`, `ckd`, `pregnancy`).
   - Injects matching lab tests (e.g. point-of-care glucose for diabetes, obstetric ultrasound for pregnancy).
   - Validates using `medical_linter.py`.
2. **AI-Assisted Drafter (`backend/main.py:draft_case`):**
   - Initiated by faculty with topic, specialty, learner level, and source notes.
   - Optionally queries PubMed/OpenAlex clinical evidence (`retrieve_evidence`).
   - Dispatches prompt to an external LLM completion API (or produces a structured scaffold fallback).
   - Normalizes generated JSON into a draft record in `case_drafts`.

---

## 5. Validation Coverage
The current validation engine (`backend/generator/medical_linter.py`) covers:
- **Acid-Base Chemistry:** Validates Arterial Blood Gas parameters via the Henderson-Hasselbalch equation ($pH = 6.1 + \log_{10}\frac{[HCO_3^-]}{0.0307 \times PaCO_2}$) with a 0.06 tolerance.
- **Basic Hemodynamics:** Confirms $SBP > DBP$, biological survival ranges ($50 \le SBP \le 280$, $25 \le HR \le 240$), pulse pressure $\ge 15\text{ mmHg}$, shock index consistency ($HR/SBP \ge 0.85$ if diagnosis indicates shock), and hypertensive emergency thresholds ($SBP \ge 180 \text{ and } DBP \ge 120$).
- **Structural Integrity:** Verifies required fields, at least 2 structured investigations, at least 1 indicated investigation, at least 2 differential diagnoses, and at least 1 critical safety error.
- **Medication Contraindications:** Static allergy cross-reactions, pregnancy contraindications, and nephrotoxic drug flags via `clinical_rules.py`.

---

## 6. Versioning Architecture
- Cases carry semantic versioning (`1.0.0`, `1.1.0`), auto-incremented by `next_case_version()`.
- On publication, complete immutable JSON snapshots are persisted to `case_versions` and `rubric_versions` with SHA-256 content hashes.
- Session encounters record `case_version` and `rubric_version` pins, guaranteeing that subsequent edits or archetype updates never invalidate historical assessment records.

---

## 7. Publication and Approval Controls
- `backend/case_lifecycle.py` enforces a 5-state lifecycle: `Draft` $\to$ `Clinical Review` $\to$ `Approved` $\to$ `Published` $\to$ `Retired`.
- Separation of duties is cryptographically enforced:
  - Author cannot serve as the clinical reviewer.
  - Reviewer must supply substantive clinical review notes and qualification.
  - Approver must be distinct from both the author and the reviewer.
- Automated gate checks block publication if placeholder markers (e.g., `"not configured"`, `"educator must"`, `"requires review"`) remain in investigation results.
- Retirement prevents new sessions while preserving auditability.

---

## 8. Reproducibility
- Procedural compiler accepts an optional `custom_seed` (PRNG initialization).
- Runtime simulation supports reproducible vitals jitter via `apply_variation_seed(vitals, case_id, seed)`.
- However, full case reproducibility is currently incomplete: generator version, archetype version, ruleset version, and generation metadata are not explicitly stamped or audited in the case record.

---

## 9. Current Limitations & Technical Debt
1. **Catalog Diversity:** Only 7 archetypes exist; demographic variation is limited to 4 young-adult profiles; only 3 comorbidities are supported.
2. **Missing Simulation Scenario Generation:** Generated cases lack corresponding simulation scenario files (`SimulationScenario`), breaking runtime physiological continuity.
3. **Linter Boundaries:** No age-adjusted vital ranges for pediatrics/neonates; no Stewart physicochemical acid-base / anion-gap checks; no scenario branch reachability verification.
4. **Governance Integration:** Direct procedural compilation operates outside the institutional draft workspace without candidate lifecycle tracking.
5. **Batch Generation & Analytics:** No facility for batch candidate creation, similarity/duplicate detection, or institutional curriculum coverage analytics.
