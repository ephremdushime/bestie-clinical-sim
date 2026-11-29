# Bestie Clinical Sim — Technical Pilot Candidate (v1.3.0 / Modernized)

Bestie Clinical Sim is a web-first virtual clinical teaching hospital and simulation platform for medical and health-sciences learners, educators, and hospital teams. It combines guided practice encounters, controlled faculty-created examinations, indication-based investigations, structured OSCE assessment, educator and hospital workspaces, institutional administration, bounded AI patient dialogue/case drafting, and a separate WebXR/3D desktop ward capability.

**Important:** This is a hardened technical pilot candidate for controlled evaluation, **not** a clinically validated, independently penetration-tested, institutionally approved, or production-certified product. All bundled clinical cases are fictional teaching scenarios and require qualified clinical faculty review against current Rwanda Ministry of Health and WHO guidance before real student cohort use (`docs/CLINICAL_FACULTY_VALIDATION_PACK.md` and `docs/PRODUCTION_RELEASE_GATE.md`). Scoring logic is formative and unvalidated; never use it alone for high-stakes progression or clinical care, and never enter real patient-identifiable data.

## Included capabilities

- **Student Learning Lab & Practice Mode:** Flagship severe respiratory presentation (`respiratory-severe-001`) plus 11 additional fictional clinical cases (`12` built-in cases total), structured 8-stage encounter progression, patient dialogue, live physiological deterioration & clinical safety alerts, indication-based investigations, prescriptions & bedside interventions, management planning, reflection, and formative debriefing.
- **Examination & OSCE Mode:** Institution-scoped faculty exams with hidden cases, join codes, enforced exam time limits, one attempt per learner account, pinned case/rubric versions, and SHA-256 tamper-evident faculty certification. Student exam submission receipts withhold hidden diagnoses and rubric answers.
- **Role-Isolated Workspaces:** 14 distinct RBAC roles across learners, educators/supervisors, bedside clinicians, specialist queues (pharmacy/lab/radiology), hospital census/triage/bed-board, and institutional/platform administrators — strictly isolated by `institution_id`.
- **Institutional Identity & Onboarding:** PBKDF2-SHA256 (`310,000` iterations) password hashing, revocable bearer sessions, per-institution onboarding policies (`approval_required`, `domain_verified`, `invite_only`, `closed`), single-use SHA-256 admin-issued password resets with session revocation, and fail-closed unverified SSO (`HTTP 501`) pending verified IdP integration.
- **Case Authoring & Case Factory 2.0:** Evidence-assisted drafting and deterministic procedural scenario generation (strictly entering `draft` state, enforcing author != reviewer separation of duties and 17-dimension medical linting). Drafts require faculty review before publication.
- **Observability & Containerization:** Structured JSON request/auth-failure logging with `X-Request-ID` propagation and automatic credential/token redaction, live DB `/api/health` checks, unprivileged backend container execution (`appuser`), container `HEALTHCHECK` definitions, and Nginx security headers/CSP.
- **Separate 3D / VR Clinical Ward (`/?vr=1`):** Isolated lazy-loaded 3D clinical ward with desktop compatibility mode and WebXR capability detection. Physical headset compatibility (Meta Quest 2/3) has **not** been certified on hardware; the primary institutional entry format is web-based.
- **Privacy:** SQLite stores synthetic/fictional encounter data, learner account metadata, and tamper-evident hash-chained audit logs. Never enter real patient records or PHI.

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

In development, legacy token gates are available for local testing. Shared `PILOT_ACCESS_TOKEN` and `EDUCATOR_ACCESS_TOKEN` values are **not accepted for protected routes in production**. Production requires provisioned account bearer sessions. Provision accounts from the trusted server shell with `python scripts/provision_account.py`; the utility prompts for passwords without echoing them. Users can change their password from the signed-in sidebar. Account provisioning is not exposed as a public registration endpoint; institutional SSO, password recovery, and centralized lifecycle management are still not implemented.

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

See `docs/PRODUCT_SPECIFICATION.md`, `docs/AI_SOURCE_GOVERNANCE.md`, `docs/PRODUCTION_RELEASE_GATE.md`, and `docs/TEST_RESULTS.md`.


## AI Clinical Scenario Engine (1.1.1)

The educator console supports evidence-assisted case drafting. It can query PubMed and Europe PMC, pass retrieved citation metadata/eligible abstracts to the optional configured language model, persist drafts in SQLite, record review notes, and publish an educator-attested case into the case registry. See `docs/AI_CASE_FACTORY.md` for endpoints, controls and limitations.

Important: the source search is evidence discovery, not clinical verification. A fallback draft is only a scaffold. Educator attestation does not independently certify clinical accuracy; complete the review checklist before publishing.

Collaboration WebSocket security includes short-lived single-use tickets, production Origin allowlisting, same-institution room checks, and a per-connection message rate limit.

### Existing Docker database volume upgrade note

The API image runs as the unprivileged `appuser`. A newly initialized `clinical_sim_data` named volume receives the image's `/data` directory ownership. If upgrading a deployment whose existing volume was previously written by a root-running container, check ownership before starting the upgraded API. Back up the database first, stop the stack, then run this one-time ownership repair:

```sh
docker compose stop api
docker compose run --rm --user root --entrypoint sh api -c 'chown -R appuser:app /data'
docker compose up -d
```

Run the repair only when inspection confirms the volume is not writable by `appuser`; it recursively changes ownership of the mounted `/data` volume. Confirm the service is healthy and verify the database after the upgrade. This procedure is not a substitute for a tested backup and restore.

