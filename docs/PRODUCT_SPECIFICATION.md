# Product Specification — Bestie Clinical Sim (Authoritative · WP-14 Reconciled)

**Document Status:** Single Authoritative Product Specification (reconciled under Engineering Remediation Protocol v1.0 · WP-14)  
**Product Owner:** Bestie Companies Ltd  
**Release Classification:** Hardened engineering remediation build — **NOT approved for student pilot** pending independent security review, qualified clinical faculty case/medication sign-off, medical education rubric validation, physical hardware testing, and institutional governance approval (`RELEASE_STATUS.md`).

> **Clinical & Educational Boundary:** Bestie Clinical Sim is an educational clinical reasoning and simulation platform using strictly fictional patient scenarios. It is **not** a clinical decision support tool, diagnostic system, treatment authorization system, or clinical competency certification authority. Real patient-identifiable data (PHI) must never be entered or transmitted.

---

## 1. Platform Architecture & Supported Environment

- **Backend:** Python 3.10+ · FastAPI (`uvicorn`) · SQLite (development/pilot storage; PostgreSQL migration planned for production scale) with append-only encounter ledger (`encounter_events`), unified hash-chained audit service (`audit_events` + external HMAC signing secret), and deterministic physiology replay (`simulation.py`).
- **Frontend:** Node.js 20+ · React 18 · Vite 5 (`React.lazy` role-split bundles), WCAG-oriented keyboard landmarks, ARIA semantics, `prefers-reduced-motion` support, and mid-session 401 session-expiry recovery.
- **3D / WebXR Clinical Bay (`/?vr=1`):** Separate lazy-loaded Three.js WebGL/WebXR view. Defaults truthfully to a **procedural anatomical rig** (`procedural_anatomical_rig`); zero photorealistic `.glb` models are packaged in `public/models/manifest.json`. Desktop WebGL2 browsers run Desktop 3D fallback; unsupported/no-WebGL devices fall back cleanly to the 2D Web Chart (`/`). Physical headset validation (Meta Quest 2/3/3S, PICO 4) is **pending hardware execution** (`docs/VR_DEVICE_COMPATIBILITY_MATRIX.md`).

---

## 2. Identity, RBAC, Multi-Tenancy & Security Controls (WP-01 to WP-06)

- **14 Institutional Roles:** `learner`, `medical_student`, `nursing_student`, `nurse`, `doctor`, `senior_doctor`, `lab_scientist`, `radiologist`, `pharmacist`, `educator`, `clinical_supervisor`, `hospital_admin`, `institution_admin`, `platform_admin`.
- **Authentication & Sessions:** PBKDF2-HMAC-SHA256 (`310,000` iterations) password hashes, revocable bearer tokens, single-use admin-issued password resets with session revocation, per-institution onboarding policies (`approval_required`, `domain_verified`, `invite_only`, `closed`). Institutional SSO remains disabled fail-closed (`HTTP 501`) pending verified IdP code/signature exchange; MFA is not yet implemented.
- **Centralized REST & WebSocket Authorization (`session_authorization.py`):** Session ownership or explicit educator/owner collaborator grant required across both HTTP and WebSocket channels; institution membership alone never grants access to another learner's encounter; newly added collaborators do not receive historical event transcripts unless explicitly granted; revocation disconnects active WebSocket sessions immediately.
- **Server-Derived Encounter Roles (`encounter_roles.py`):** Client-supplied `role_claim` / `encounter_role` fields are ignored/rejected; deny-by-default role matrix prevents students from escalating to doctor/nurse/pharmacist/examiner and never translates platform administration into clinical authority.
- **Server-Clock Examination Integrity (`exam_integrity.py`):** Authoritative server clock enforced uniformly across REST, WebSocket actions, interventions, submissions, scoring, and reconnection; reconnecting does not reset the timer; double-submission blocked (HTTP 409).
- **Fail-Closed Pinned Case & Rubric Snapshots (`snapshot_validator.py`):** Missing, corrupted, or hash-mismatched case snapshots fail closed with HTTP 409 and flag sessions for investigation (`integrity_status = 'investigation_required'`); no route silently falls back to live built-in `CASES`.
- **Unified Cryptographic Audit Service (`audit_service.py`):** Single canonical SHA-256 hash chain + optional external HMAC signing (`AUDIT_SIGNING_SECRET` / `AUDIT_SIGNING_KEY_FILE`), serialized chain head, SQLite immutability triggers (`BEFORE UPDATE`/`BEFORE DELETE`), and fail-closed verification (detects missing hashes, modifications, deletions, or reordering).
- **Strict Cross-Institution Tenant Isolation (`hospital_workflows.py`, `department_transfers.py`):** All operational beds, patients, prescriptions, investigations, notes, triage records, handovers, and communications require explicit `institution_id NOT NULL`; zero `OR institution_id IS NULL` fallbacks; demo fixtures isolated into read-only `hospital_demo_fixtures`; cross-tenant `institution_id` query/body overrides rejected with HTTP 403 and audited.

---

## 3. Built-In Fictional Clinical Case Library (Reconciled: 12 Cases)

The repository packages **12 built-in fictional clinical cases** in `backend/cases/*.json` paired with 12 deterministic physiological scenarios in `backend/scenarios/*.json`. **All 12 cases are currently `approval_status: "pending_faculty_review"` (`reviewing_clinician: null`) and require qualified clinical faculty review and approval before pilot use:**

| # | Case ID | Specialty | Clinical Review Priority | Approval Status |
| :--- | :--- | :--- | :--- | :--- |
| 1 | `respiratory-severe-001` | Emergency / Internal Medicine | Very high | `pending_faculty_review` |
| 2 | `pregnancy-001` | Obstetrics | Very high | `pending_faculty_review` |
| 3 | `pph-001` | Obstetrics / Emergency | Very high | `pending_faculty_review` |
| 4 | `dka-001` | Endocrinology / Emergency | Very high | `pending_faculty_review` |
| 5 | `acs-stemi-001` | Cardiology / Emergency | Very high | `pending_faculty_review` |
| 6 | `sepsis-urosepsis-001` | Internal Medicine / Critical Care | Very high | `pending_faculty_review` |
| 7 | `peds-dehydration-001` | Paediatrics | Very high | `pending_faculty_review` |
| 8 | `malaria-001` | Internal Medicine | High | `pending_faculty_review` |
| 9 | `trauma-001` | Emergency / Trauma Surgery | High | `pending_faculty_review` |
| 10 | `burn-001` | Emergency / Surgery | High | `pending_faculty_review` |
| 11 | `surgical-abdomen-001` | General Surgery | High | `pending_faculty_review` |
| 12 | `pediatric-001` | Paediatrics | High | `pending_faculty_review` |

All structured case files and deterministic patient dialogues are validated for cross-engine consistency by `backend/clinical_content_validator.py` (WP-07). Generated drafts (`case_lifecycle.py` / Case Factory 2.0) always enter `draft` status, strip caller-supplied approval fields, and require independent clinician review (`author != reviewer`) prior to publication.

---

## 4. Clinical Simulation, Medication Safety & OSCE Assessment (WP-08 & WP-09)

- **Medication & Intervention Safety (`medication_safety.py`, `clinical_rules.py`):** Centralized 20-item formulary validation (unknown IDs, invalid routes, out-of-range doses, invalid frequencies, and duplicate non-repeatable administrations rejected before physiological mutation), live contraindications (allergies/cross-reactivity, pregnancy, renal impairment, hypotension GTN, paediatric aspirin/fixed boluses, active haemorrhage antiplatelets, and DKA fluids-before-insulin prerequisites), and strict prescribing / pharmacist verification / eMAR administration role separation. Qualified clinician/pharmacist approval of all rules is required prior to pilot.
- **Assessment & OSCE Integrity (`osce_engine.py`):**
  - Immutable versioned rubrics (`osce_rubric_versions` with `BEFORE UPDATE`/`BEFORE DELETE` triggers + SHA-256 `rubric_hash`; baseline `osce-rubric-1.0.0` explicitly labelled `formative_unvalidated`).
  - Separated immutable evidence collection (`osce_evidence_bundles` with SHA-256 `evidence_hash` + immutability triggers) and pure deterministic scoring (`score_evidence_bundle`), with fail-closed reproducibility verification (`GET /api/educator/evaluations/{id}/reproduce`) and full educator evidence inspection (`GET /api/educator/evaluations/{id}/evidence`).
  - Finalized assessment evidence (submitted or OSCE-evaluated sessions) is locked against learner edits across REST (including `/corrigendum`) and WebSocket (HTTP 409 / WS error + audit).
  - Student-facing outputs distinguish `formative_learning_feedback` from `educator_reviewed_assessment` and explicitly state `is_clinical_competency_certification: false` and `is_licensing_qualification: false`.

---

## 5. Voice, AI Boundaries & Operational Readiness (WP-11 & WP-12)

- **AI & Voice Safety (`ai_voice_safety.py`, `docs/VOICE_AND_AI_SAFETY_POLICY.md`):** External LLMs are strictly passive phrasing layers and cannot alter deterministic physiology or authorize/dispense/administer medications. Outbound prompts are screened for prohibited real-patient PHI markers; provider failures use bounded timeout + single retry and fail over cleanly to deterministic engines with explicit unavailability notices. Learner speech audio is processed ephemerally in memory only (`audio_retained: false`, zero disk persistence).
- **Backup, Recovery & Monitoring (`scripts/backup_database.py`, `backend/core/observability.py`, `docs/BACKUP_RECOVERY_AND_OPERATIONS.md`):** Online SQLite backups with authenticated encryption at rest (`AES-256-GCM` or `PBKDF2-HMAC-SHA256-CTR-ETM` fallback), external key loading, manifest SHA-256 verification, clean-environment restore drills, structured JSON logs with secret/PII redaction, and non-PII admin metrics (`GET /api/admin/operational-metrics`) tracking auth failures, WebSocket rejections, and abnormal session activity.

---

## 6. Known Limitations & Outstanding Non-Engineering Gates

1. All 12 built-in clinical cases and 20 medication safety rules await independent qualified clinical faculty sign-off.
2. Assessment rubrics remain `formative_unvalidated` and require medical education psychometric review before high-stakes use.
3. Independent external security review / penetration test has not yet been performed.
4. Physical VR headset testing (Meta Quest 2/3/3S, PICO 4) and manual screen-reader (NVDA/VoiceOver) user testing have not yet been executed; no photorealistic `.glb` assets are packaged.
5. Institutional SSO (OIDC/SAML), MFA, PostgreSQL production persistence, external audit-chain anchoring, and external AI/voice provider DPAs remain open prior to production rollout.
