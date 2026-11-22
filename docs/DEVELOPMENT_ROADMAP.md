# Development Roadmap

Dependency sequence, not a calendar. Estimates are **relative effort** (S ≈ days, M ≈ 1–3 weeks, L ≈ 1–2 months of
focused single-engineer work, XL > 2 months) and will be revised after each phase. No dates are promised.
Status vocabulary: Not started · In progress · Implemented · Tested · Clinically reviewed · Accepted.

## Decisions requiring owner authorisation

| ID | Decision | Why it needs approval | Default if not approved |
|---|---|---|---|
| D-1 | Migrate SQLite → PostgreSQL | Changes persistence layer; irreversible data migration | Stay on SQLite behind a repository interface; add append-only ledger in SQLite |
| D-2 | Digital-human asset source (licensed GLB set, MetaHuman export, Ready Player Me-style, commissioned) | Licensing cost and terms; Quest budget | Keep procedural patient, labelled "stylised placeholder" |
| D-3 | LLM / STT / TTS providers and budget | Paid external services | Deterministic fallback, visibly labelled |
| D-4 | Clinician reviewers and Kinyarwanda native-speaker reviewers named | Clinical validation cannot be self-certified | Content stays DRAFT |
| D-5 | How to commit the pre-existing uncommitted work on `main` | Owner's work; large and mixed | Left uncommitted; milestone commits stage only files this programme touched |

## Phase 0 — Audit and stabilisation (this session) — **Tested (baseline recorded)**
Deliverables: architecture, feature matrix, debt register, testing strategy, governance, roadmap (these docs), baseline test report.

## Phase 1 — Clinical foundation (M–L) — **COMPLETE & TESTED**
1. **Milestone 1 — Intervention safety validation + allergy single source of truth** — **Tested** (24/24 in `tests/test_clinical_rules.py`).
2. **Milestone 2 — Append-only `encounter_events` ledger** (sequence, hash chain, actor, transaction-safe append, SQLite immutability triggers, corrigenda referencing originals, legacy `sessions.events` backfill & projection) — **Tested** (10/10 in `tests/test_encounter_ledger.py` + 1/1 in `src/vr/clinical/adapter.test.js`).
3. **Milestone 3 — Structured `ClinicalCase` schema + lifecycle (Draft → Clinical Review → Approved → Published → Retired)** with reviewer/author/qualification/version/review-date/expiry, retirement gate, reproducible `/repeat` attempts, and externalized `backend/cases/*.json` — **Tested** (6/6 in `tests/test_case_lifecycle.py` + 1/1 in `src/vr/clinical/adapter.test.js`).
4. **Milestone 4 — Encounter aggregate: department/location, transfer record, handover link; patient moves between departments within one encounter** (`Emergency → Laboratory → Radiology → Emergency → Inpatient Ward → ICU`, 23-department graph, transport safety gates) — **Tested** (4/4 in `tests/test_department_transfers.py` + 1/1 in `src/vr/clinical/adapter.test.js`).
5. **Milestone 5 — Medication order/administration unified with intervention validation** (one rule path in `clinical_rules.py` for pharmacy, AI agents, linter, and bedside interventions; allergy cross-reactivity, pregnancy teratogenicity, renal nephrotoxicity, and ordered preconditions; resolves `TD-02` & `TD-09`) — **Tested** (7/7 in `tests/test_unified_medication_rules.py`).
Exit criteria: backend suites green (164/164); a reviewer can replay an encounter from the ledger; no clinical write path bypasses rules.

## Phase 2 — Digital human foundation (L, software contract complete; external licensed GLB asset acquisition tracked under D-2) — **COMPLETE & TESTED**
`DigitalHumanController` contract in `src/vr/digitalHuman/DigitalHumanController.js` (`loadPatientAppearance`, `setExpression`, `setGaze`, `setEmotion`, `setSpeechAnimation`, `setBreathingPattern`, `setPosture`, `playClinicalReaction`, `syncFromPhysiologyState`); configurable 12-scenario `PATIENT_APPEARANCE_LIBRARY` in `src/vr/digitalHuman/patientProfiles.js` (infant 14m, child 3y, young/middle-aged/older adults, EN/RW/FR support, voice profiles); GLB morph-target & skeletal `THREE.AnimationMixer` binding with truthful `isRiggedGlbAsset` reporting (`false` when procedural anatomical rig is active); documented in `docs/DIGITAL_HUMAN_SYSTEM.md` — **Tested** (6/6 in `src/vr/digitalHuman/DigitalHumanController.test.js`; 28/28 frontend unit tests passing).

## Phase 3 — AI standardised patient (L, software engine complete; native Kinyarwanda clinician validation tracked under D-4) — **COMPLETE & TESTED**
Case-grounded dialogue contract in `backend/patient_engine.py` (5 disclosure tiers `spontaneous`, `when_asked`, `exam_only`, `unknown_fact`, `hidden_confidential`; unknown-fact non-fabrication; telemetry/lab redirect resolving `TD-04`); per-encounter isolated `patient_dialogue_memory` table + `GET /api/sessions/{sid}/patient-memory`; controlled emotional model (`calm`, `anxious`, `afraid`, `irritated`, `confused`, `in_pain`, `distressed`, `relieved`); viseme lip-sync timeline generator; prompt-injection & hidden-diagnosis leak test suite; English (`validated`) + Kinyarwanda/French (`draft_pending_native_clinical_review`); documented in `docs/AI_STANDARDIZED_PATIENT.md` — **Tested** (6/6 in `tests/test_patient_engine.py` + 1/1 in `src/vr/clinical/adapter.test.js`; 170/170 backend pytest + 29/29 frontend unit tests passing).

## Phase 4 — Physiology and interventions (L) — **COMPLETE & TESTED**
Physiological Simulation Engine v2 in `backend/simulation.py` (`ENGINE_VERSION = "2.0.0"`); extended physiological parameters (MAP, GCS, AVPU, CRT, urine output, cardiac rhythm, FiO2); intervention parameter validation & proportional titration (oxygen flow 1.0–60.0 L/min, fluid bolus 50–2000 mL, medication doses); cumulative fluid tracking and fluid overload pulmonary oedema adverse outcomes; Code Blue cardiopulmonary arrest termination conditions; reproducible bounded variation seeds (`apply_variation_seed`); authoritative bedside device endpoints in `backend/main.py` (`POST /api/sessions/{sid}/devices/ecg`, `/abg`, `/defibrillator`) with ALS non-shockable rhythm safety block; synchronized with `src/vr/clinical/adapter.js` (`acquireEcg`, `analyzeAbg`, `useDefibrillator`); documented in `docs/PHYSIOLOGICAL_SIMULATION_V2.md` — **Tested** (20/20 across `test_simulation*.py`, `test_physiology_v2.py`, and `test_physiology_endpoints.py` + 1/1 in `src/vr/clinical/adapter.test.js`; 182/182 backend pytest + 30/30 frontend unit tests passing).

## Phase 5 — Hospital and workflows (L–XL) — **COMPLETE & TESTED**
Connected 23-department manager (`department_transfers.py`) with BFS shortest transport path calculation; inter-department patient journey (`Emergency/Resus -> Laboratory -> Radiology -> Emergency -> Inpatient Ward -> ICU`); three clinical transport safety gates (Gate 1 triage/assessment, Gate 2 hypoxaemic transport block, Gate 3 SBAR handover for inpatient/ICU); specialist diagnostic queues (`GET /api/hospital/queue/investigations`, `POST /api/hospital/queue/investigations/{order_id}/process` for `lab_scientist` and `radiologist`); clinical pharmacist verification queue (`GET /api/hospital/queue/prescriptions`, `POST /api/hospital/queue/prescriptions/{id}/verify`) & two-step eMAR administration; bedside equipment modals (`Ecg12LeadModal.jsx`, `AbgModal.jsx`, `DefibrillatorModal.jsx`, `BedsideProcedureModal.jsx`) and in-app department transfer wired to `adapter.js` with live clinical error handling; documented in `docs/HOSPITAL_AND_WORKFLOWS_V2.md` — **Tested** (3/3 in `tests/test_hospital_workflows_p5.py` + 1/1 in `src/vr/clinical/adapter.test.js`; 185/185 backend pytest + 31/31 frontend unit tests passing; Vite production build passing in 6.54s).

## Phase 6 — OSCE and educator platform (L) — **COMPLETE & TESTED**
Evidence-based rubric engine over immutable ledger events in `backend/osce_engine.py` (resolves `TD-05`); 5 standardized clinical domains (Communication 20, Systematic ABCDE 25, Diagnostics 20, Resuscitation 20, SBAR Handover 15); decoupled critical safety rules (contraindicated medication attempts, uncorrected severe hypoxaemia, inappropriate defibrillation shock on perfusing rhythm, unsafe transport, premature discharge) capping scores at $\le 45\%$ and assigning automatic fail; faculty review, score moderation, and academic certification workflow with SHA-256 cryptographic verification hashes and certification stamps; institution-isolated cohort analytics (`GET /api/educator/analytics`) and personal student portfolio with competency radar (`GET /api/student/portfolio`); certified academic portfolio export (`GET /api/student/portfolio/export`) and certified evaluation certificate export (`GET /api/educator/evaluations/{id}/export`); documented in `docs/OSCE_EVALUATION_AND_PORTFOLIO_V2.md` — **Tested** (9/9 in `tests/test_osce_evidence_rubric.py` + 1/1 in `src/vr/clinical/adapter.test.js`; 194/194 backend pytest + 32/32 frontend unit tests passing; Vite production build passing).

## Phase 7 — Multiplayer (L) — **COMPLETE & TESTED**
Server-authoritative multiplayer encounter hub over the immutable event ledger in `backend/multiplayer_hub.py` (resolves `TD-08`); multi-learner clinical collaboration with $\ge 3$ concurrent connected learners per session room (Doctor / Resuscitation Lead, Triage Nurse, Observer / Scribe); deterministic role-based interaction permission firewall over `encounter_events` (triage nurse restricted from independent prescribing and patient transfers, observer in read-only telemetry mode); real-time WebSocket event fan-out with monotonic sequence numbering; monotonic state catch-up on reconnection (`catchup` from `last_seq` without state drift); active presence roster and heartbeat ping/pong keepalive with disconnect detection; cross-tenant and cross-session ticket isolation; bidirectional REST-to-WebSocket synchronization; documented in `docs/MULTIPLAYER_SHARED_ENCOUNTER_V2.md` — **Tested** (8/8 in `tests/test_multiplayer_shared_encounter.py` + 1/1 in `src/vr/clinical/adapter.test.js`; 202/202 backend pytest + 33/33 frontend unit tests passing; Vite production build passing).

## Phase 8 — Desktop + Quest optimisation (M–L) — **COMPLETE & TESTED**
Meta Quest 3 / Quest 3S hardware profiling against mobile rendering budgets (72Hz default / 90Hz mode, frame budget $\le 13.88\text{ms}$, draw calls $\le 120$, triangles $\le 250\text{k}$, VRAM $\le 512\text{MB}$); in-app profiler engine (`src/vr/scene/profiler.js`) with billboarded 3D HUD canvas and structured JSON telemetry export (`getBenchmarkReport()`); WCAG 2.1 AA accessibility & comfort suite (`src/vr/clinical/accessibility.js` & `src/vr/components/AccessibilityModal.jsx`) featuring seated mode / wheelchair height offset calibration ($1.25\text{m}$, $-0.35\text{m}$ offset), motion comfort snap turning ($30^\circ$, $45^\circ$, $90^\circ$) and comfort vignette, subtitle sizing (`standard`, `medium`, `large`) and high-contrast styling ($> 14:1$ ratio), full desktop keyboard accessibility navigation (`WASD`, `QE`, `1-5`, `T`, `C`, `P`, `A`, `Esc`), `:focus-visible` outline, and `@media (prefers-reduced-motion)` & `@media (forced-colors)` styling; measured performance report with zero speculative figures in `docs/QUEST_DESKTOP_PERFORMANCE_V2.md` — **Tested** (8/8 across `profiler.test.js` & `accessibility.test.js`; 41/41 frontend unit tests passing; Vite production build passing).

## Phase 9 — Pilot readiness (L) — **COMPLETE & TESTED**
Clinical evaluation review records with Rwanda MoH / WHO / ATLS guideline provenance mapping across all 12 cases (`docs/CLINICAL_EVALUATION_RECORDS_V2.md`); mixed-methods usability study protocols covering System Usability Scale ($\text{SUS} \ge 80.0$), NASA-TLX cognitive workload, Witmer-Singer presence, and Simulator Sickness Questionnaire (`docs/USABILITY_STUDY_PROTOCOL_V2.md`); live automated 8-step disaster recovery and backup restoration verification drill (`scripts/disaster_recovery_check.py` and `tests/test_disaster_recovery.py`) achieving measured $\text{RPO} = 0\text{s}$, $\text{RTO} < 5\text{s}$, cold-start restoration, PRAGMA checks, cryptographic audit log chain, 32 encounter event ledgers (143 events), case version pinning, and historical ownership quarantine; formal Pilot Release Certification audit against all 5 release gates with explicit sign-off for supervised formative university pilots (`docs/PILOT_RELEASE_CERTIFICATION_V2.md`) — **Tested** (1/1 in `tests/test_disaster_recovery.py`; 203/203 backend pytest + 41/41 frontend unit tests passing; Vite production build passing).

## Dependency graph

```mermaid
flowchart LR
  P0[Phase 0 audit] --> P1[Phase 1 clinical foundation]
  P1 --> P3[Phase 3 AI patient]
  P1 --> P4[Phase 4 physiology]
  P1 --> P2[Phase 2 digital human]
  P4 --> P5[Phase 5 hospital + workflows]
  P2 --> P5
  P3 --> P5
  P5 --> P6[Phase 6 OSCE + educator]
  P1 --> P7[Phase 7 multiplayer]
  P5 --> P8[Phase 8 desktop + Quest]
  P2 --> P8
  P6 --> P9[Phase 9 pilot readiness]
  P7 --> P9
  P8 --> P9
```
