# Master Architecture — Bestie Virtual Teaching Hospital

Status: living document. Phase 0 audit performed 2026-11-19 against branch `feature/virtual-teaching-hospital`
(created from `main` @ `e347f28`, with the owner's uncommitted working-tree changes carried over untouched).
Every statement in "Verified current architecture" was confirmed by reading source in this repository.
Statements in "Target architecture" are design intent, not capability.

> Educational simulation only. Fictional patients only. Not clinical decision support and not a substitute for
> supervised clinical training. See `CLINICAL_SAFETY_AND_GOVERNANCE.md`.

## 1. Verified current architecture

| Layer | What exists (file) | Notes |
|---|---|---|
| Web client | React 18 + Vite 5 (`src/App.jsx` 133 KB monolith; `src/views/{Encounter,Worklist,EducatorConsole,AdminConsole}View.jsx`; `src/components/AnimatedAuthModal.jsx`; `src/config/roles.js`; `src/utils/api.js`) | Single SPA. `App.jsx` holds most state and workflow UI. |
| VR / 3D client | Three.js 0.169 (`src/vr/VRApp.jsx` 117 KB; `src/vr/scene/*`, `src/vr/components/*Modal.jsx`, `src/vr/clinical/adapter.js`, `src/vr/audio/*`) | All geometry is procedural (boxes/cylinders/lathes). `assetLoader.js` can load GLB but no `.glb/.gltf` file exists in the repo (`public/models/.gitkeep` only). |
| Clinical adapter | `src/vr/clinical/adapter.js` | Shared REST client used by VR; mirrors Web session API (start, ask, examine, intervene, order, handover, OSCE). |
| API | FastAPI app `backend/main.py` (196 KB; 98 route decorators across `main.py`, `auth_routes.py`, `enterprise_routes.py`) + routers `auth_routes.py`, `enterprise_routes.py` | Single process modular-monolith-in-progress; most routes still defined in `main.py`. |
| Physiology | `backend/simulation.py` + `backend/scenarios/*.json` (12 scenarios) | Deterministic replay of the session event log; stage lookup tables, not a continuous model. |
| Clinical rules | `backend/clinical_rules.py` (Milestone 1) | Allergy truth + intervention validation. See §4. |
| Encounter event ledger | `backend/encounter_ledger.py` (Phase 1 Milestone 2) | Append-only relational `encounter_events` ledger with per-session `seq`, SHA-256 hash chain, immutability triggers, corrigenda (`corrigendum_of`), and single-writer projection to `sessions.events`. See §5. |
| Hospital department graph & transfers | `backend/department_transfers.py` (Phase 1 Milestone 4) | 23-department virtual teaching hospital topology, BFS transport route calculation, clinical transport safety gates, and `patient_transfers` continuity records. See §7. |
| Hospital workflows | `backend/hospital_workflows.py` (141 KB): beds, triage, formulary + pharmacist check, eMAR, investigation queue, notes, SBAR handover, OSCE stations/evaluation, replay, portfolio | Tables created lazily by `init_hospital_schema`. |
| AI staff | `backend/agents.py`: 8 agent personas, tool execution, deterministic fallback replies, optional OpenAI-compatible LLM | Agents call deterministic tools; replies are advisory text. |
| AI patient | `/api/sessions/{id}/chat` in `main.py`: optional OpenAI-compatible LLM, otherwise keyword-rule fallback keyed on `case_id` | See Technical Debt TD-04. |
| Case content & lifecycle | `backend/cases/*.json` (12 externalized seed cases) + `backend/case_lifecycle.py` (`clinical_cases`, `case_lifecycle_events` 5-state governance) + `approved_cases`/`case_versions`/`rubric_versions` tables + `generator/compiler.py` + 7 archetypes + `generator/medical_linter.py` | Versioned and hash-pinned per session; full `Draft → Clinical Review → Approved → Published → Retired` lifecycle. See §6. |
| Identity & tenancy | `backend/identity.py` (institutions, users, auth_sessions, audit_events), `auth_routes.py`, `enterprise.py` (SSO config, SCIM, hash-chained departmental audit) | Role map mirrored in `src/config/roles.js`. |
| Persistence | SQLite (`CLINICAL_SIM_DB`, default `backend/clinical_sim.db`; `*.db` gitignored) | Session event log is a JSON text column on `sessions`. |
| Real-time | `WS /ws/rooms/{room}` in `main.py` | Authenticated one-time tickets, institution-scoped, rate-limited **text chat only**; in-memory room registry (single process). |
| Voice | Browser `SpeechSynthesis` / `getUserMedia` in `src/vr/audio/voice.js`; server STT proxy `POST /api/voice/transcribe` (OpenAI-compatible, env-configured) | English only. No lip-sync from audio. |
| Deployment | `Dockerfile.backend`, `Dockerfile.frontend`, `nginx.conf`, `docker-compose.yml`, `docker-compose.prod.yml`, `.github/workflows/ci.yml`, `scripts/{backup_database,disaster_recovery_check,provision_account,seed_accounts}.py` | CI definition exists; not re-run in this audit (no network to GitHub). |

### 1.1 Module dependency map (as implemented)

```mermaid
flowchart TD
  subgraph Clients
    WEB[src/App.jsx + src/views/*]
    VR[src/vr/VRApp.jsx + scene/* + components/*]
    AD[src/vr/clinical/adapter.js]
    VOICE[src/vr/audio/voice.js]
  end
  VR --> AD
  VR --> VOICE
  WEB -->|REST /api| MAIN
  AD -->|REST /api| MAIN
  WEB -->|WS tickets| MAIN
  subgraph Backend[FastAPI process]
    MAIN[main.py routes + CASES + chat + assessment report]
    AUTH[auth_routes.py]
    ENT[enterprise_routes.py / enterprise.py]
    ID[identity.py]
    HW[hospital_workflows.py]
    AG[agents.py]
    SIM[simulation.py]
    RULES[clinical_rules.py]
    GEN[generator/compiler.py + medical_linter.py]
  end
  MAIN --> AUTH & ENT & ID & HW & AG & SIM & RULES & GEN
  HW --> SIM & GEN & ID & AG
  AG --> SIM & GEN
  ENT --> ID
  AUTH --> ID
  SIM --> SCN[(scenarios/*.json)]
  RULES -. reads rule data .-> SCN
  MAIN --> DB[(SQLite)]
  HW --> DB
  AG --> DB
  ID --> DB
  MAIN -. optional .-> LLM[(OpenAI-compatible LLM / STT)]
  AG -. optional .-> LLM
```

Direction rules for new code (enforced by review, to be enforced by import-lint later):
`routes → application services → domain (simulation, clinical_rules) → data`. Domain modules must not import
FastAPI, SQLite or HTTP clients. AI modules may *read* domain truth and *propose* text; they never write domain state.

## 2. Target architecture (modular monolith)

One FastAPI process, one authoritative encounter state, explicit domain packages. No microservices (no technical
requirement demonstrated). Migration of SQLite → PostgreSQL is **planned, not started**, and is gated on explicit
authorisation because it changes the persistence layer (see Roadmap Phase 1, decision D-1).

```
backend/
  api/            thin routers (v1 groups mirror the protocol: encounters, cases, assessments …)
  domain/
    encounter/    encounter aggregate, append-only event ledger, transfers, handover
    physiology/   deterministic engine (today: simulation.py)
    rules/        intervention / medication / safety rules (today: clinical_rules.py)
    assessment/   rubric + evidence-based grading (today: part of hospital_workflows.py + make_report)
    cases/        case registry, lifecycle, review status
  ai/             provider-independent LLM / STT / TTS ports + case-grounded dialogue + memory
  infra/          persistence, migrations, realtime hub, logging
```

Refactor is incremental: new behaviour lands in new modules with tests; existing modules are strangled, not rewritten.

## 3. Cross-cutting invariants (must hold at every milestone)

1. **Clinical truth is server-side and deterministic.** Vitals, findings, results and consequences come from scenario
   data + the event log. LLM output is presentation only.
2. **Rejected ≠ silently dropped.** A refused clinical action produces an audit event; it never produces fake success.
3. **One source of truth per fact.** A fact (e.g. allergy) is stored once in structured form; dialogue, pharmacy,
   agents and assessment all read it through one function.
4. **Fallbacks are labelled.** Any non-LLM / mock path is reported as such in API output and UI.
5. **Tenant scoping on every read/write**, enforced server-side.

## 4. Milestone 1 architecture delta (this branch)

Problem found: the Web UI "Empiric IV antibiotics" button calls `POST /api/sessions/{id}/intervene` with `antibiotics`.
That path applied the physiological benefit **without any allergy check**, while the pharmacy path
(`create_prescription_and_administer`) did check — via a case-id string special-case. Meanwhile the case's patient
history text said "no known allergies" and the wristband / fallback dialogue said penicillin allergy.

Change:
* `backend/clinical_rules.py` — `documented_allergies()` (structured, single source) and `validate_intervention()`.
* Scenario JSON gains `patient.allergies[]` and per-intervention `allergy_sensitive_classes` /
  `unspecified_agent_policy` (rule *data* lives with the scenario and its review status).
* `POST /api/sessions/{id}/intervene` validates before applying; a refusal returns HTTP 409, leaves physiology
  unchanged, and appends a `sim_intervene_rejected` event.
* `simulation.evidence()` surfaces rejected events as patient-safety flags that flow into the debrief.
* Case dialogue facts for `respiratory-severe-001` now agree with the structured allergy record.

See `FEATURE_IMPLEMENTATION_MATRIX.md` for status and `TESTING_STRATEGY.md` for evidence.

## 5. Phase 1 Milestone 2 architecture delta (Append-Only Encounter Event Ledger)

Problem found (`TD-03`): encounter events were stored only as a JSON array in `sessions.events`, read-modify-written by
`save_event` in `main.py` and 7 direct `UPDATE sessions SET events=?` statements across `hospital_workflows.py` and
`agents.py`. Any concurrent write or async LLM turn holding an earlier snapshot could overwrite intermediate events, and
events lacked monotonic sequence numbers, immutability enforcement, hash chaining, or a structured corrigendum mechanism.

Change:
* `backend/encounter_ledger.py` — relational `encounter_events` table with `UNIQUE(session_id, seq)`, SQLite
  `BEFORE UPDATE` and `BEFORE DELETE` immutability triggers (`encounter events are append-only`), and per-session
  SHA-256 hash chain (`prev_hash` -> `event_hash` from `GENESIS`).
* Single-writer event persistence: all writes in `main.py`, `hospital_workflows.py`, and `agents.py` now go through
  `encounter_ledger.append_event()`, which atomically computes `MAX(seq) + 1`, inserts into `encounter_events`, and
  projects the ordered payloads back to `sessions.events` for backwards compatibility.
* Legacy backfill: pre-existing `sessions.events` JSON rows without ledger rows are automatically backfilled into
  `encounter_events` on first read/write.
* Corrigenda (`append_corrigendum` and `POST /api/sessions/{sid}/events/{event_id}/corrigendum`): amendments record a
  new `corrigendum` event referencing `corrigendum_of` without modifying the original record.
* Ledger inspection & verification (`GET /api/sessions/{sid}/events`, plus `ledger_verification` in `/encounter` and
  `/replay`), with learner-facing redaction of hidden `case_id` during controlled exams.

## 6. Phase 1 Milestone 3 architecture delta (Structured Clinical Case Factory & 5-State Lifecycle)

Problem found: the 12 built-in cases were embedded inline inside `main.py`, and educator case drafting lacked the full
5-state governance lifecycle (`Draft → Clinical Review → Approved → Published → Retired`), structured clinical reviewer
qualification/expiry metadata, retirement session gates, and reproducible repeat-attempt session initialization.

Change:
* Externalized all 12 built-in seed cases into `backend/cases/<case_id>.json`, loaded in canonical order by
  `case_lifecycle.load_builtin_cases()`.
* `backend/case_lifecycle.py` — `clinical_cases` and append-only `case_lifecycle_events` (protected by `BEFORE UPDATE`
  and `BEFORE DELETE` triggers), enforcing `Draft → Clinical Review → Approved → Published → Retired`.
* Schema + medical linter gate (`validate_case_factory_schema`) before entering `clinical_review` or `approved`,
  checking all Section 12 fields, rejecting placeholder results, and running `medical_linter.lint_clinical_scenario`.
* Separation of duties (`author_user_id != reviewer_user_id`), mandatory `reviewer_qualification`, `review_notes`, and
  `review_expiry_date`.
* Retirement enforcement (`is_case_retired`): retired cases are hidden from `GET /api/cases` and blocked from new or
  repeat sessions (`HTTP 409`), while historical sessions pinned to `case_versions` continue to work and replay.
* Reproducible repeat practice attempts (`POST /api/sessions/{sid}/repeat`): creates a new practice session pinned to
  the exact same `(case_id, case_version, rubric_version)` with optional `variation_seed` (forbidden in `exam` mode).

## 7. Phase 1 Milestone 4 architecture delta (Connected Hospital Department Graph & Multi-Department Transfers)

Problem found: `buildRoom(phenotype, department)` in VR swapped 3D rooms visually and `record_sbar_and_disposition`
allocated a bed on final handover, but there was no persistent hospital department topology, transport route solver,
or multi-hop transfer engine allowing a patient to travel through `Emergency → Laboratory → Radiology → Emergency →
Inpatient Ward → ICU` within a single continuous encounter.

Change:
* `backend/department_transfers.py` — defines all 23 hospital departments/zones required by Part VII Section 9,
  with rooms, equipment availability, assigned staff roles, acuity levels, and BFS shortest transport route calculation.
* `patient_transfers` relational table + `sessions.current_department` / `sessions.current_room` columns.
* Three clinical transport safety gates:
  1. Blocks transferring a patient before initial triage or clinical assessment.
  2. Blocks transporting a critically hypoxaemic patient (`SpO2 < 90%` without oxygen) to non-resuscitation diagnostic
     departments (`laboratory`, `radiology`, `physiotherapy`, `waiting_area`).
  3. Requires a structured SBAR handover (`sbar` or `handover_id`) when transferring to inpatient, obstetric,
     paediatric, surgical, or ICU units.
* Encounter continuity: every transfer record snapshots authoritative `patient_status` (vitals, status, NEWS2, clock),
  carries forward `outstanding_investigations` and `active_treatments`, updates bed allocation, and appends an
  immutable `patient_transfer` event to `encounter_events`.





---

## Case Factory 2.0 Architecture Addendum (`CF2-SPEC-001`)
Bestie Virtual Teaching Hospital implements **Case Factory 2.0** (`backend/generator/models.py`, `variation.py`, `medical_linter.py`, `factory.py`, `case_factory_routes.py`, and `src/components/CaseFactoryWorkspace.jsx`) to scale clinically coherent scenario authoring toward ~1,000 institutional cases:
- **Canonical Separation:** `ClinicalCaseBlueprint`, `PatientVariant`, `SimulationScenario`, `AssessmentBlueprint`, `EvidenceBundle`, and `GeneratedCaseInstance`. Every generated case is atomically paired 1:1 with its authoritative `SimulationScenario` (persisted in `case_scenarios` and embedded in immutable `case_versions` snapshots).
- **Deterministic Reproducibility & Audit:** Explicit seed, versioned archetypes (`v2.0.0`), generator (`v2.0.0`), clinical ruleset (`v0.2.0`), medical linter (`v2.0.0`), SHA-256 content hashes, persisted `case_generation_operations` audit log, and cryptographic replay verification (`/api/case-factory/operations/{generation_id}/replay`).
- **Expanded Variation & Compatibility Engine:** 10 versioned archetypes, 10 physiological age groups (neonate to geriatric), 12 Fitzpatrick I–VI demographic profiles, pregnancy/trimester/postpartum context, 12+ comorbidities, 6 allergy profiles, 4 severities, 5 presentations, 10 pathology-mapped complications, 4 treatment responses, 4 progression profiles, and 5 resource settings guarded by explicit `COMPAT-*` clinical compatibility rules.
- **Strict Governance:** Direct `auto_approve` bypasses are disabled (`HTTP 403`). Every procedural, batch, and AI-drafted case enters `Draft` in `clinical_cases` (`Draft → Clinical Review → Approved → Published → Retired`), with optional institutional family-level approval envelopes (`approved_archetype_families`) strictly bounded to approved parameters. See `docs/CASE_FACTORY_2.0_SPECIFICATION.md`.
