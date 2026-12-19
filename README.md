# Bestie Clinical Sim — Hardened Remediation Build (v1.3.0)

Bestie Clinical Sim is a web-first virtual clinical teaching hospital and simulation platform for medical and health-sciences learners, educators, and hospital teams. It combines guided practice encounters, controlled faculty-created examinations, indication-based investigations, structured formative OSCE assessment, educator and hospital workspaces, institutional administration, bounded AI patient dialogue/case drafting, and a separate WebXR/3D desktop ward capability.

**Important:** This is an engineering-remediated development build (**not approved for student pilot** — see `RELEASE_STATUS.md`). It is **not** clinically validated, independently penetration-tested, institutionally approved, or production-certified. All **12** built-in clinical cases are fictional teaching scenarios marked `pending_faculty_review` and require qualified clinical faculty sign-off against current Rwanda Ministry of Health and WHO guidance before real student cohort use. Scoring logic (`osce-rubric-1.0.0` / `formative_unvalidated`) is for educational simulation only — never use it for clinical licensing, competency certification, or real patient care, and never enter real patient-identifiable data (PHI).

## Authoritative Documentation (WP-14 Reconciled)

- **Product Specification:** `docs/PRODUCT_SPECIFICATION.md`
- **Feature Implementation Matrix:** `docs/FEATURE_IMPLEMENTATION_MATRIX.md`
- **Current Verified Test Results:** `docs/TEST_RESULTS.md`
- **Release & Pilot Gate Status:** `RELEASE_STATUS.md`
- **Specialized Readiness Docs:** `docs/VR_DEVICE_COMPATIBILITY_MATRIX.md`, `docs/VOICE_AND_AI_SAFETY_POLICY.md`, `docs/BACKUP_RECOVERY_AND_OPERATIONS.md`, `docs/FRONTEND_ACCESSIBILITY_REVIEW.md`

## Included capabilities

- **Student Learning Lab & Practice Mode:** **12 built-in fictional clinical cases** (`backend/cases/*.json`) paired with 12 deterministic physiological scenarios (`backend/scenarios/*.json`), reconciled for cross-engine dialogue consistency (`backend/clinical_content_validator.py`) and currently marked `pending_faculty_review`.
- **Examination & OSCE Mode:** Institution-scoped faculty exams with hidden cases, server-authoritative exam expiry enforced across REST and WebSocket (`exam_integrity.py`), fail-closed case snapshots (`snapshot_validator.py`), immutable versioned OSCE rubrics (`osce_rubric_versions`), frozen encounter evidence bundles (`osce_evidence_bundles`), reproducible scoring, post-finalization learner edit locks, and non-certification educational assessment exports.
- **Role-Isolated Multi-Tenant Workspaces & Multiplayer:** 14 distinct RBAC roles strictly isolated by `institution_id` (zero NULL-tenant operational fallbacks), centralized REST/WebSocket session authorization (`session_authorization.py`), server-controlled encounter roles (`encounter_roles.py`), centralized 20-item formulary & medication safety (`medication_safety.py`), and unified cryptographic audit logging (`audit_service.py`).
- **Institutional Identity & Onboarding:** PBKDF2-SHA256 (`310,000` iterations) password hashing, revocable bearer sessions, per-institution onboarding policies (`approval_required`, `domain_verified`, `invite_only`, `closed`), single-use SHA-256 admin-issued password resets with session revocation, and fail-closed unverified SSO (`HTTP 501`) pending verified IdP integration.
- **Case Authoring & Case Factory 2.0:** Evidence-assisted drafting and deterministic procedural scenario generation (strictly entering `draft` state, stripping caller-supplied approval fields, enforcing author != reviewer separation of duties and medical linting). Drafts require independent clinician review before publication.
- **Backup, Recovery & Observability:** Authenticated encrypted SQLite backup & clean-environment restore (`scripts/backup_database.py --encrypt` / `--restore`, `scripts/disaster_recovery_check.py`), structured JSON logging with `X-Request-ID` propagation and secret/PII redaction (`backend/core/observability.py`), and non-PII operational anomaly metrics (`GET /api/admin/operational-metrics`).
- **Separate 3D / VR Clinical Ward (`/?vr=1`):** Isolated lazy-loaded 3D clinical ward using the built-in **procedural anatomical rig** (zero photorealistic `.glb` models are packaged in `public/models/manifest.json`), with Desktop 3D and 2D Web Chart fallbacks. Physical headset compatibility (Meta Quest 2/3/3S, PICO 4) has **not** yet been verified on hardware.
- **Voice & AI Safety:** External LLMs cannot modify deterministic physiology or authorize/dispense medications; outbound prompts screen for prohibited real-patient PHI; learner audio is processed ephemerally in memory only (`audio_retained: false`) with automatic text/browser fallbacks.

## Local development

Requirements: Python 3.10+ and Node.js 20+.

### Backend

```bash
cd backend
python -m venv .venv
# Windows: .venv\\Scripts\\activate
source .venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```

### Frontend (new terminal, project root)

```bash
npm install
npm run dev
```

Open the Vite URL shown in the terminal (normally `http://localhost:5173`). Vite proxies `/api` and `/ws` to `localhost:8000`.

In development, legacy token gates are available for local testing. Shared `PILOT_ACCESS_TOKEN` and `EDUCATOR_ACCESS_TOKEN` values are **not accepted for protected routes in production**. Production requires provisioned account bearer sessions (`python scripts/provision_account.py`) or institution-policy-controlled onboarding (`approval_required`, `domain_verified`, `invite_only`, `closed`). Institutional SSO remains disabled fail-closed (`HTTP 501`) and MFA is not yet implemented.

## Optional language model

Copy `.env.example` to `.env` in the project root, then set these variables there for local development or in your deployment secret manager. The backend reads the project-root `.env` file automatically; environment variables already supplied by the operating system take precedence. Keep `.env` private and never commit it. Set these variables on the **backend only**:

```env
LLM_BASE_URL=https://api.openai.com/v1
LLM_API_KEY=your_secret_key
LLM_MODEL=your_model_name
```

Never put API keys in React, browser storage, a public repository, or a client-side `.env` variable. If no real model is configured (sample placeholder values do not count) or a request fails, patient dialogue uses a deterministic case-fact fallback. Case drafting returns a template if the configured model is unavailable or fails to return valid JSON.

## Docker

Copy `.env.example` to `.env`, replace all example secrets, configure the exact frontend origins, and read `docs/PILOT_READINESS_AND_DEPLOYMENT.md` before using Docker Compose. Put the service behind managed HTTPS and restrict network access. Do not expose a development deployment publicly.

## API overview

- `GET /api/health`
- `GET /api/cases` — public-safe case summaries only
- `POST /api/sessions` — start practice or join an exam by code
- `POST /api/sessions/{id}/chat`
- `POST /api/sessions/{id}/investigations`
- `POST /api/sessions/{id}/finish`
- `POST /api/educator/case-draft`
- `POST /api/educator/exams`
- `GET /api/educator/dashboard`
- `POST /api/educator/exams/{id}/close`
- `WS /ws/rooms/{room}` — basic text collaboration

## Release 1.3.0 changes

- Added per-session bearer secrets; only a hash is stored in SQLite, and production session operations require the matching session secret.
- Removed the hidden case ID, case title, and pass mark from the student-facing exam-start response.
- Added fail-closed production configuration validation for strong distinct access secrets and explicit non-local CORS origins.
- Added isolated regression tests for session authorization, exam confidentiality, AI draft persistence, publication and restart recovery.

## Release 1.2.0 changes

- Fixed an examination confidentiality defect: submitting an exam no longer returns the hidden diagnosis or scoring breakdown to the student response. The full report is stored for educator review.
- Updated the student report view so exam submissions show a pending-review receipt rather than practice feedback.
- Added automated regression assertions for exam confidentiality and production-mode token enforcement.

## Known limitations and next steps

1. Individual provisioned accounts, per-institution learner onboarding policies (`approval_required`, `domain_verified`, `invite_only`, `closed`), single-use SHA-256 admin-issued password resets with session revocation, and hash-chained audit attribution are implemented. Institutional SSO remains disabled fail-closed (`HTTP 501`) pending verified OIDC/SAML code exchange and signature validation; MFA is not yet implemented.
2. Scoring and OSCE domain metrics are formative educational feedback only; they are not validated against faculty marking or high-stakes clinical competence benchmarks.
3. Exam settings include duration and pass mark; pass/fail thresholds require formal institutional review before operational use.
4. Built-in and educator-authored cases require signed qualified clinical faculty review (`docs/CLINICAL_FACULTY_VALIDATION_PACK.md`) before student cohort deployment; Kinyarwanda (`rw`) and French (`fr`) dialogue packs remain `draft_pending_native_clinical_review`.
5. Evidence-assisted case drafting queries PubMed / Europe PMC for leads only; it does not establish clinical truth automatically.
6. Imaging schematics are educational illustrations, not diagnostic radiographs/CTs/ultrasounds.
7. The separate 3D / WebXR clinical ward (`/?vr=1`) is verified in desktop browsers only; physical headset compatibility (Meta Quest 2/3) has not been certified on hardware.
8. Automated backend, frontend, E2E, and local isolated DR checks do **not** replace external staging deployment rehearsal, TLS/domain hardening, off-host encrypted backups, an independent third-party penetration test, or institutional/ethics sign-off (`docs/PRODUCTION_RELEASE_GATE.md` and `RELEASE_STATUS.md`).

See `docs/PRODUCT_SPECIFICATION.md`, `docs/FEATURE_IMPLEMENTATION_MATRIX.md`, `docs/TEST_RESULTS.md`, and `RELEASE_STATUS.md`.


## AI Clinical Scenario Engine (1.1.1)

The educator console supports evidence-assisted case drafting. It can query PubMed and Europe PMC, pass retrieved citation metadata/eligible abstracts to the optional configured language model, persist drafts in SQLite, record review notes, and publish an educator-attested case into the case registry. See `docs/AI_CASE_FACTORY.md` for endpoints, controls and limitations.

Important: the source search is evidence discovery, not clinical verification. A fallback draft is only a scaffold. Educator attestation does not independently certify clinical accuracy; complete the review checklist before publishing.

Collaboration WebSocket security includes short-lived single-use tickets, production Origin allowlisting, centralized session ownership or explicit collaborator authorization (never institution membership alone), server-derived encounter roles, server-clock exam expiry enforcement, and a per-connection message rate limit.

### Existing Docker database volume upgrade note

The API image runs as the unprivileged `appuser`. A newly initialized `clinical_sim_data` named volume receives the image's `/data` directory ownership. If upgrading a deployment whose existing volume was previously written by a root-running container, check ownership before starting the upgraded API. Back up the database first, stop the stack, then run this one-time ownership repair:

```sh
docker compose stop api
docker compose run --rm --user root --entrypoint sh api -c 'chown -R appuser:app /data'
docker compose up -d
```

Run the repair only when inspection confirms the volume is not writable by `appuser`; it recursively changes ownership of the mounted `/data` volume. Confirm the service is healthy and verify the database after the upgrade. This procedure is not a substitute for a tested backup and restore.

