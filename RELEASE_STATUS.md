# Bestie Clinical Sim — Release Status

## Release classification
**Hardened technical pilot candidate (modernized on branch `feat/modernization-hardening`). Not production-certified, not clinically validated, not independently penetration-tested, and not institutionally approved.** No production deployment is recorded.

## Verified engineering evidence
Following the WP0–WP7 modernization and security hardening programme on `feat/modernization-hardening`:
- **Authentication & identity hardening (WP1–WP2):** Standardized `/api/auth/me` contract (`authenticated: true`), PBKDF2-SHA256 (`310,000` iterations), institutional onboarding policies (`approval_required`, `domain_verified`, `invite_only`, `closed`), single-use SHA-256 password reset with session revocation, fail-closed unverified SSO (`HTTP 501`), and removal of Three.js from the login critical path (`-94.8%` login bundle reduction).
- **UI/UX, role isolation & respiratory focus (WP3–WP5):** Shared clinical design tokens & primitives, collapsible mobile drawer navigation (`320px`–`1440px`), student dashboard prioritizing the flagship respiratory medicine scenario (`respiratory-severe-001`), 8-stage encounter progress & safety banners, modularized Hospital Census/Triage workspace with educational-simulation boundary banner, and cross-tenant RBAC isolation tests across Educator, Hospital, and Admin portals.
- **Architecture, VR separation & observability (WP6):** Role-specific `React.lazy` code-splitting (`App-*.js` reduced `60.6%`), software-WebGL stabilization in `VRApp.jsx` (restoring headless Playwright VR checks to 100% pass without reducing hardware GPU fidelity), FastAPI `lifespan` migration, structured JSON logging with `X-Request-ID` & automatic secret/token redaction, live DB `/api/health` checks, reproducible `npm ci`, and container `HEALTHCHECK` definitions.
- **Test & DR evidence:** See `docs/TEST_RESULTS.md` for exact executed test counts, measured performance benchmarks, and isolated backup/restore drill outputs.

These checks verify the tested code paths and build configuration only. They do not replace independent clinical, institutional, staging-environment, or external security review.

## Release gates — current state

| Gate | Status | Evidence needed to change status |
|---|---|---|
| Gate 0: Automated engineering checks | **PASS** (local branch verification; push PR for fresh CI + Docker build verification) | Run GitHub Actions on PR/merge and archive run link & container image digest |
| Gate 1: Clinical/faculty review of each case and rubric | **BLOCKED (NOT REVIEWED)** | Signed qualified clinician review against current Rwanda MoH/WHO guidance, version/hash, conditions, and review expiry |
| Gate 1b: Assessment validity/reliability | **BLOCKED (UNVALIDATED)** | Blueprint, anchored rubric, independent scoring study, fairness/accommodation review, and approved formative/summative boundary |
| Gate 2: Institutional and ethics determination | **BLOCKED (PENDING)** | Written institutional sponsor & ethics/IRB determination and exact pilot scope |
| Gate 2b: Privacy/data governance | **BLOCKED (PENDING)** | Approved data map, retention/deletion policy, notice/consent, and LLM subprocessor/data-transfer review |
| Gate 3: External staging deployment and operational controls | **NOT RUN** | Institution-controlled HTTPS staging deploy, monitoring/alerting, incident runbook, rollback test, and off-host encrypted backup restore drill |
| Gate 3b: Local isolated SQLite backup & DR script drill | **PASS (Synthetic DB only)** | Repeat against real staging database with off-host encrypted storage |
| Gate 4: Independent security assessment | **NOT PERFORMED (RELEASE BLOCKER)** | Signed scope, independent assessor penetration test report, remediation, and retest |
| Physical VR headset & assistive-tech validation | **NOT RUN** | On-device Meta Quest testing and manual screen-reader (NVDA/VoiceOver) evaluation |

See `docs/PRODUCTION_RELEASE_GATE.md` and the associated faculty, institutional, external-security, and staging-rehearsal packs. Templates are not evidence of completed approvals.

## Safe use while blocked
Use only supervised technical demonstrations with fictional cases and synthetic data. Never enter real patient-identifiable information. Do not use scores for progression, licensing, credentialing, clinical decisions, or other high-stakes decisions. Do not describe this release as clinically validated, independently penetration-tested, institutionally approved, or production-ready.

## Outstanding product limitations
- Scoring remains formative and unvalidated.
- Educator case attestation does not independently certify clinical accuracy.
- Kinyarwanda (`rw`) and French (`fr`) dialogue translations remain `draft_pending_native_clinical_review`.
- Live LLM/evidence retrieval, provider data-retention terms, and prompt-injection resilience require institutional verification before enabling external models.
- Institutional SSO remains disabled fail-closed (`HTTP 501`) until verified OIDC/SAML authorization-code exchange and JWKS/signature validation is implemented; MFA and external SCIM/directory sync are not production-certified.
- Physical VR headset compatibility (Meta Quest 2/3) has not been validated on hardware in this audit; initial institutional entry is web-first.
