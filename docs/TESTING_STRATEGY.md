# Testing Strategy and Executed Test Report

Audit and Phase 0 / Milestone 1 execution date: 2026-11-19 · branch `feature/virtual-teaching-hospital`.

> **Rule:** Never report a test as passing if it was not executed. Every test count below was executed in this environment and verified via command logs.

---

## 1. Executed Baseline & Milestone 1 Test Results

| Suite | Command | Result | Scope & Notes |
|---|---|---|---|
| **Frontend Unit Tests** | `npm run test:unit` (`node --test src/vr/clinical/adapter.test.js src/vr/audio/voice.test.js src/vr/audio/stethoscopeAudio.test.js src/vr/digitalHuman/DigitalHumanController.test.js`) | **PASS — 30 / 30** (15.5s) | VR clinical adapter (`start`, `ask`, `askWithMetadata`, `getPatientMemory`, `examine`, `intervene`, parameterized `intervene`, `acquireEcg`, `analyzeAbg`, `useDefibrillator`, `order`, `consultAgent`, `prescribe`, `submitHandover`, `resume`, Stage 2/4/5 methods, `getEventLedger`, `submitEventCorrigendum`, `repeatEncounter`, case lifecycle governance, `getHospitalDepartments`, `getPatientTransfers`, `transferPatient`), voice controller state machine, stethoscope audio & bedside procedures manifest, and Phase 2 `DigitalHumanController` contract + 12-case `PATIENT_APPEARANCE_LIBRARY` + physiology-to-animation synchronization. |
| **Frontend Production Build** | `npm run build` (`vite build`) | **PASS** (16.7s) | 72 modules transformed, bundle emitted to `dist/`. Note: `VRApp` (389.4 kB) and `roles` (586.2 kB) exceed 500 kB chunk warning; code-splitting tracked in Phase 8. |
| **Backend Pytest Suite (Baseline + Phases 1, 3, & 4)** | `.venv\Scripts\python.exe -u -m pytest -v` | **PASS — 182 / 182** | 113 baseline tests + 24 Milestone 1 (`test_clinical_rules.py`) + 10 Milestone 2 (`test_encounter_ledger.py`) + 6 Milestone 3 (`test_case_lifecycle.py`) + 4 Milestone 4 (`test_department_transfers.py`) + 7 Milestone 5 (`test_unified_medication_rules.py`) + 6 Phase 3 (`test_patient_engine.py`) + 9 Phase 4 (`test_physiology_v2.py`) + 3 Phase 4 (`test_physiology_endpoints.py`). |
| **Browser E2E (Playwright)** | `npm run test:e2e` / `npx playwright test --config=playwright.backend.config.js` | **NOT RUN IN THIS SESSION** | Requires live browser + local server port binding. Must be executed and recorded before claiming browser E2E completion. |
| **Meta Quest Hardware Profiling** | WebXR on physical Meta Quest 3 / 3S | **NOT RUN** | Requires physical headset hardware. `docs/ENGINE_BENCHMARK_QUEST3.md` defines target budgets only. |

### 1.1 Windows Sandbox Note for Backend Pytest

On Windows, FastAPI/Starlette `TestClient` uses `anyio` + `asyncio.new_event_loop()`, which calls `socket.socketpair()`. On Windows, `socket.socketpair()` binds and connects an ephemeral TCP socket on `127.0.0.1`. Standard sandbox mode blocks local TCP loopback socket binding (`socket.socketpair()` blocks indefinitely), whereas pure unit/SQLite tests that do not instantiate an `asyncio` event loop run inside the standard sandbox. Full `TestClient` suites therefore require loopback socket permission on Windows.

---

## 2. Testing Architecture by Layer

### 2.1 Backend & Clinical Domain (`tests/test_*.py`)

1. **Deterministic Physiology & Clinical Rules (`test_simulation.py`, `test_simulation_integration.py`, `test_clinical_rules.py`)**
   - Reproducibility: identical `(scenario, events)` inputs always produce identical `(clock, vitals, status, stage)`.
   - Pre-intervention validation: `clinical_rules.validate_intervention(scn, case, key)` executes before any physiological state transition.
   - Refusal auditing: rejected interventions return HTTP 409, leave vitals and simulated clock unchanged, and append a `sim_intervene_rejected` event that surfaces in `simulation.evidence()` and the session debrief (`critical_flags`).
   - Single source of truth for allergies: `clinical_rules.documented_allergies(case, scn)` reads structured `scenario.patient.allergies` first, then `case.allergies`, and refuses to parse free-text dialogue history as clinical truth.

2. **Identity, RBAC, and Multi-Tenant Isolation (`test_identity.py`, `test_auth_routes.py`, `test_identity_routes.py`, `test_role_isolation_strict.py`, `test_tenant_isolation_security.py`, `test_enterprise_and_multi_tenancy.py`)**
   - 14 roles enforced server-side (`require_permissions`).
   - Institution-scoped isolation across sessions, exams, case drafts, published cases, queues, dashboards, and WebSocket tickets.
   - Hash-chained departmental audit log (`verify_audit_log_chain`).

3. **Case Versioning, Snapshot Integrity & Exam Confidentiality (`test_case_versioning.py`, `test_case_snapshot_integrity.py`, `test_version_hash_integrity.py`, `test_assessment_pin_enforcement.py`, `test_exam_integrity.py`)**
   - Every session pins `case_version` and `rubric_version` with SHA-256 content digest verification (`_validated_snapshot`).
   - Tampered or missing snapshots fail closed (HTTP 409) without falling back to mutable current content.
   - Exam mode hides `case_id`, diagnosis, vitals, and rubric scores from learner responses.

4. **AI Workforce, Hospital Workflows & Voice (`test_ai_workforce_and_hospital_workflows.py`, `test_vr_voice.py`, `test_compiler.py`)**
   - 8 AI clinical staff personas with deterministic tool execution and safety handoffs (e.g., high NEWS2 escalation, pharmacist allergy interception).
   - Triage, investigation ordering/processing, pharmacy formulary/eMAR two-step administration, SOAP notes, SBAR handover, and OSCE station evaluation.
   - Henderson-Hasselbalch acid-base validation, hemodynamic plausibility checks, and teratogenicity/nephrotoxicity/allergy linting (`medical_linter.py`).

5. **WebSocket Security & Operational Resilience (`test_websocket_security.py`, `test_websocket_security_edge_cases.py`, `test_backup_database.py`, `test_provision_account.py`)**
   - Single-use short-lived room tickets, institution room boundaries, revocation checks, Origin allowlisting, and per-connection rate limits.
   - SQLite online backup integrity check and disaster-recovery verification.

---

## 3. Milestone Test Matrix (Upcoming Phases)

| Phase / Milestone | Required New Automated Tests |
|---|---|
| **Phase 1 — Milestone 2 (Append-Only Encounter Event Ledger)** | Concurrent event append test (no lost updates), sequence monotonicity, per-encounter SHA-256 event hash chain verification, immutability trigger test (UPDATE/DELETE rejected), legacy `sessions.events` read compatibility. |
| **Phase 1 — Milestone 3 (Case Lifecycle & Schema Validation)** | State transitions (`Draft → Clinical Review → Approved → Published → Retired`), self-review prohibition in all environments, mandatory clinician reviewer metadata, schema linter check on all 12 built-in cases + 7 archetypes. |
| **Phase 1 — Milestone 4 (Department Transfers & Encounter Continuity)** | Multi-department transfer (`Emergency → Radiology → Emergency → Ward → ICU`) preserving encounter ID, prior findings, open investigation orders, eMAR history, and mandatory SBAR handover gate. |
| **Phase 2 (Digital Human Controller)** | Unit tests for `DigitalHumanController` contract (`loadPatientAppearance`, `setExpression`, `setGaze`, `setEmotion`, `setSpeechAnimation`, `setBreathingPattern`, `setPosture`, `playClinicalReaction`), fallback behaviour when GLB asset is absent, physiology-to-animation mapping consistency. |
| **Phase 3 (Case-Grounded AI Standardized Patient)** | Disclosure rule tests (no leaked hidden diagnosis when directly asked), unknown-fact non-fabrication test, repeated-question consistency, per-encounter memory isolation, prompt-injection resistance, network failure graceful fallback. |
| **Phase 4 (Physiology Engine v2 & Equipment Integration)** | Dose/parameter bounds, contraindicated intervention adverse-outcome progression, time-dependent pharmacokinetics/oxygen titration, deterministic replay seed test, ECG/Defibrillator/ABG backend event validation. |
| **Phase 5–6 (Flagship End-to-End Journey & Evidence-Based OSCE)** | End-to-end automated test of `respiratory-severe-001` from registration/triage → history → physical exam → investigations → oxygen + safe antibiotic management → nurse/pharmacist teamwork → SBAR handover → ICU transfer → evidence-based OSCE rubric evaluation. |


---

## Case Factory 2.0 & CI Stabilization Test Coverage
| Test Suite | Scope & Assertions |
|---|---|
| `tests/test_case_factory_v2.py` | Verifies canonical 6-entity packaging + playable paired `SimulationScenario`, deterministic seed reproducibility & SHA-256 cryptographic replay, all 17 Medical Linter v2.0.0 dimensions, `COMPAT-*` clinical compatibility rejection rules, deduplicated batch candidate generation across all 10 archetypes, `HTTP 403` blocking of `auto_approve`, institutional family-envelope approval vs outside-envelope block (`HTTP 422`), reviewer assignment separation of duties, side-by-side comparison, duplicate detection, and truthful 5-tier coverage analytics. |
| `tests/test_compiler.py` | Backward-compatibility verification of procedural compiler and Henderson-Hasselbalch / hemodynamic / contraindication checks. |
| `tests/test_case_lifecycle.py` | 5-state lifecycle transitions, separation of duties, immutable SHA-256 snapshots, and retirement session gates across all 12 built-in cases. |
| `tests/browser/*.spec.js` | Frontend Playwright suite (10 tests) including 3D WebGL auth portal, VR bedside procedures (`vr-canvas` mount + IV/BVM/ECG modals), learner workflows, diversity, and responsive layouts run against the built Vite preview bundle. |
| `e2e/clinical-workflows.spec.js` | Live FastAPI backend + frontend Playwright E2E workflows (3 tests) covering practice encounters, controlled exam code creation (`.created-code strong`) & hidden grading, hospital triage board (`Receive patient`), AI nurse & pharmacist eMAR, and hospital admin isolation. |
