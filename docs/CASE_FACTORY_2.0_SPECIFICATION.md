# Case Factory 2.0 — Technical Specification & Clinical Governance Standard
**Bestie Virtual Teaching Hospital — System Specification CF2-SPEC-001**
**Generator Version:** `2.0.0` · **Medical Linter Version:** `2.0.0` · **Clinical Ruleset Version:** `0.2.0`

---

## 1. Purpose & Architectural Scope
Case Factory 2.0 prepares Bestie Virtual Teaching Hospital for scalable production of ~1,000 clinically coherent, reproducible simulation cases without compromising physiological fidelity or clinical governance.

**Core Principles:**
1. **Atomic Case + Simulation Packaging:** No case is generated without its corresponding 1:1 `SimulationScenario` configuration, `AssessmentBlueprint`, and `EvidenceBundle`.
2. **Deterministic Reproducibility:** Given identical `(archetype_id, archetype_version, variant_parameters, generator_version, ruleset_version, seed)`, Case Factory 2.0 reproduces byte-for-byte identical case IDs, payloads, scenarios, and SHA-256 content hashes.
3. **Draft-Only Entry & Non-Bypassable Governance:** Every procedurally generated or AI-drafted case enters `Draft`. Direct `auto_approve` / auto-publish pathways are disabled (`HTTP 403`).
4. **Truthful Clinical Validity Reporting:** Automated linting checks structural, mathematical, and rule-based plausibility only and MUST NEVER be described as proof of clinical validity.

---

## 2. Canonical Domain Architecture (`backend/generator/models.py`)

```mermaid
flowchart LR
    BP["ClinicalCaseBlueprint (Versioned Archetype)"] --> GEN["Case Factory 2.0 Engine (Seeded)"]
    VAR["PatientVariant (Compatibility-Checked)"] --> GEN
    GEN --> PKG["GeneratedCaseInstance (Draft Only)"]
    PKG --> CASE["Runtime Clinical Case"]
    PKG --> SIM["SimulationScenario (1:1 Paired)"]
    PKG --> RUB["AssessmentBlueprint (100-pt Rubric)"]
    PKG --> EVB["EvidenceBundle (Guideline Provenance)"]
    PKG --> META["GenerationMetadata (Seed + SHA-256 Hashes)"]
    PKG --> VAL["ValidationReport (17-Dimension Medical Linter)"]
```

| Entity | Responsibility | Key Fields |
|---|---|---|
| `ClinicalCaseBlueprint` | Disease archetype independent of patient demographics | `blueprint_id`, `archetype_id`, `archetype_version`, `pathophysiology`, `variation_envelope`, `baseline_vitals_rules`, `investigations_template`, `guidelines`, `source_references` |
| `PatientVariant` | Clinically compatible patient & contextual parameters | `age_years`, `age_group`, `weight_kg`, `biological_sex`, `pregnancy_status`, `gestational_weeks`, `phenotype_id`, `fitzpatrick_type`, `comorbidities`, `allergies`, `severity`, `presentation_variant`, `complications`, `treatment_response`, `progression_profile`, `resource_setting` |
| `SimulationScenario` | Authoritative bedside physiological & exam state machine | `scenario_id`, `case_id`, `patient` (allergies, pregnancy, eGFR, weight), `baseline`, `deterioration`, `interventions` (prerequisites, allergy classes, deltas), `findings`, `rules`, `branches` |
| `AssessmentBlueprint` | Structured clinical reasoning & OSCE marking rubric | `rubric_version`, `learning_objectives`, `expected_differentials`, `expected_actions`, `critical_errors`, `domains` (sum = 100 pts), `pass_threshold` |
| `EvidenceBundle` | Guideline provenance & faculty review checklist | `bundle_id`, `guidelines`, `source_references`, `clinical_rationale`, `uncertainties_for_review` |
| `GeneratedCaseInstance` | Atomic Draft package persisted to governance ledger | Combines all entities above + `GenerationMetadata` + `ValidationReport` with `lifecycle_status = "draft"` |

---

## 3. Reproducible Generation & Audit Trail (`backend/generator/factory.py`)
- **Explicit Seed:** Accepted on request or cryptographically minted (`cf2-<hex>`) and persisted.
- **Version Stamping:** Every package stamps `generator_version` (`2.0.0`), `archetype_version`, `ruleset_version` (`0.2.0`), and `linter_version` (`2.0.0`).
- **Cryptographic Hashes:** Separate SHA-256 digests over canonical JSON (excluding wall-clock timestamp) for `input_parameters_hash`, `case_content_hash`, `scenario_content_hash`, `assessment_content_hash`, `evidence_content_hash`, and `package_content_hash`, plus a normalized `clinical_fingerprint` for near-duplicate detection.
- **Audit Persistence (`case_generation_operations`):** Every single generation, batch generation, and rejected incompatible attempt is logged per institution.
- **Replay Verification (`POST /api/case-factory/operations/{generation_id}/replay`):** Re-executes generation from stored seed and inputs and asserts `replayed_package_hash == stored_package_hash`.

---

## 4. 17-Dimension Medical Linter v2.0.0 (`backend/generator/medical_linter.py`)
Every finding returns `{rule_id, category, severity, field, message, explanation, actual, expected}` accompanied by the mandatory `clinical_validity_disclaimer`.

1. **JSON / Schema & Placeholder Detection** (`ML-SCHEMA-000..004`): required fields, paired `SimulationScenario` requirement in strict mode, zero placeholder markers.
2. **Age-Specific Vital-Sign Ranges** (`ML-VITAL-AGE-001..004`): calibrated across 10 age bands from `neonate` (0–28 days) to `geriatric` (80+).
3. **Paediatric & Neonatal Safety** (`ML-PEDS-001..004`): blocks adult fixed doses in paediatrics, flags adult-only history (e.g., 30-pack-year COPD) in children, enforces neonatal weight/thermoregulation/hypoglycaemia coherence.
4. **Pregnancy & Gestational Context** (`ML-PREG-001..005`): blocks male pregnancy, reproductive age bounds (14–52), gestational weeks (4–42), pre-eclampsia requires >= 20 weeks.
5. **Haemodynamic Consistency** (`ML-HEMO-001..006`): `SBP > DBP`, age-adjusted pulse pressure, MAP, age-adjusted Shock Index for shock diagnoses, hypertensive emergency thresholds.
6. **Acid-Base Chemistry** (`ML-ABG-001..004`): Henderson-Hasselbalch equation, Winter's formula respiratory compensation warning, Anion Gap plausibility & reported-vs-calculated agreement.
7. **Electrolyte & Osmolarity Plausibility** (`ML-ELEC-001..002`): survival ranges for Na, K, Cl, Glucose, Urea, Creatinine, Lactate, and serum osmolarity (`2*Na + Glucose + Urea`).
8. **Investigation & Diagnosis Consistency** (`ML-INV-001..006`): >= 2 investigations, >= 1 appropriate, cross-check DKA/STEMI against contradictory findings.
9. **Examination & History Consistency** (`ML-EXAM-001..004`): blocks fever vs "afebrile" or hypoxaemia vs "normal oxygenation" contradictions; requires bedside `SimulationScenario.findings`.
10. **Allergy Safety & Synchronization** (`ML-ALLERGY-001..002`): prevents recommending allergens/cross-reactive drug classes in `expected_actions`; enforces 1:1 allergy sync between Case and Scenario.
11. **Medication Contraindications** (`ML-MED-001`): delegates to authoritative `clinical_rules.check_medication_contraindications`.
12. **Renal & Pregnancy Medication Constraints** (`ML-RENAL-001`, `ML-PREG-MED-001`): blocks unadjusted nephrotoxins in CKD and teratogens in pregnancy.
13. **Intervention Prerequisites & Acyclicity** (`ML-INTV-001..003`): verifies referenced prerequisites exist and form an acyclic DAG.
14. **Physiological Trajectory Consistency** (`ML-TRAJ-001..003`): verifies Case-vs-Scenario baseline alignment, strictly increasing deterioration timestamps, and valid `SBP > DBP` across stages.
15. **Assessment Rubric Completeness** (`ML-RUBRIC-001..005`): >= 2 differentials, >= 2 expected actions, >= 1 critical error, learning objectives, and domain weights summing to 100.
16. **Clinical Source Provenance** (`ML-PROV-001`): requires non-empty guideline/literature references.
17. **Scenario Branch Reachability** (`ML-BRANCH-001..003`): verifies every `response_by_stage`, `rules[].action`, and explicit `branches[]` state transition is reachable from `baseline`.

---

## 5. Meaningful Clinical Variation & Explicit Compatibility Constraints (`backend/generator/variation.py`)
- **10 Versioned Archetypes (`v2.0.0`):** `sepsis`, `acute_coronary_syndrome`, `acute_dyspnoea`, `diabetic_ketoacidosis`, `obstetric_emergency`, `pediatric_febrile_illness`, `trauma_haemorrhagic_shock`, `neonatal_sepsis`, `acute_stroke`, `postpartum_haemorrhage` — plus institutional custom blueprint authoring (`POST /api/case-factory/blueprints`).
- **12 Demographic Appearance Profiles (Fitzpatrick I–VI):** Black, White, South Asian, East Asian, Hispanic, and Middle Eastern male and female profiles with skin-tone-authentic clinical perfusion/cyanosis descriptors.
- **10 Age Groups** (`neonate` -> `geriatric`) with age-based weight estimation (`kg`).
- **5 Pregnancy Contexts:** `not_pregnant`, `first_trimester`, `second_trimester`, `third_trimester`, `postpartum`.
- **12+ Comorbidities & 6 Allergy Profiles:** diabetes (T1/T2), CKD, hypertension, asthma, COPD, heart failure, liver cirrhosis, HIV immunosuppression, sickle cell disease, anaemia, malnutrition; allergies: none, penicillin, cephalosporin, sulfonamide, NSAID, latex.
- **4 Severity Tiers, 5 Presentation Variants, 10 Pathology-Mapped Complications, 4 Treatment Responses, 4 Progression Profiles, and 5 Resource Settings** (`tertiary_icu` down to `rural_clinic`).
- **Explicit Compatibility Constraint Engine (`validate_variant_compatibility`):** deterministically rejects incompatible inputs (`COMPAT-*` error codes) before generation (e.g. pregnant male, pre-eclampsia < 20 weeks, paediatric COPD, Type 1 + Type 2 simultaneous diabetes, masked elderly presentation in young adults, incompatible complications).

---

## 6. Governance & Family-Level Approval Envelopes (`backend/case_lifecycle.py`)
- **Unified 5-State Lifecycle:** `Draft -> Clinical Review -> Approved -> Published -> Retired` for manual authoring, procedural Case Factory 2.0 generation, and AI-assisted drafting (`/api/educator/case-draft`).
- **No Direct Publication:** `POST /api/educator/generate-scenario` with `auto_approve=True` returns `HTTP 403`. Batch generation (`POST /api/case-factory/generate-batch`) produces Draft candidates only.
- **Institutional Family-Level Approval (`approved_archetype_families`):**
  - Institutions may explicitly approve a versioned archetype + permitted variation envelope (storing approver identity, clinical qualification, notes, expiry date, archetype hash, and envelope hash).
  - Candidates strictly inside an active, unexpired envelope with 0 linter errors are eligible for explicit `family-approve` (`approval_pathway = "family_approved"`).
  - Any variant outside the envelope is blocked from family approval (`HTTP 422`) and MUST undergo independent individual clinician review (`approval_pathway = "individually_reviewed"`).
- **Separation of Duties & Provenance:** Author, assigned reviewer, clinical reviewer, and publisher identities, qualifications, expiry dates, source references, and SHA-256 content hashes are preserved in append-only lifecycle events and immutable `case_versions` snapshots.

---

## 7. Truthful Acceptance & Reporting Taxonomy
The platform MUST NEVER claim that 1,000 clinically validated cases exist merely because 1,000 candidates can be generated. `/api/case-factory/analytics` and the Educator Console Case Factory 2.0 workspace report five distinct, non-conflated metrics:

| Governance Tier | Meaning | Clinical Validation Claim |
|---|---|---|
| **Generated Candidates** | Total draft packages produced by single/batch generation | Unreviewed draft output |
| **Automatically Validated Variants** | Candidates passing Medical Linter v2.0.0 with 0 errors | Structural/mathematical plausibility ONLY (NOT clinical validity) |
| **Family-Approved Variants** | Variants inside an institution's explicitly approved archetype envelope | Governed under institutional family envelope approval |
| **Individually Clinically Reviewed Cases** | Cases approved by an independent qualified clinician | Individual clinician sign-off |
| **Published Cases** | Immutable SHA-256 versioned cases live for institutional learners (reported separately from the 12 built-in reference cases) | Active institutional teaching library |
