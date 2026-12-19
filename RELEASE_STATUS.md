# Bestie Clinical Sim — Release Status (Authoritative · WP-14 Reconciled)

**Last Reconciled:** 2026-12-19  
**Protocol Baseline:** Bestie Clinical Sim — Engineering Remediation Protocol v1.0 (`WP-01` through `WP-14`)  
**Current Release Status:** **NOT APPROVED FOR STUDENT PILOT**  
**Deployment Status:** Local development and focused remediation branches only (`main` preserved untouched at `cdbe602`; no production or student-pilot deployment recorded).

> **Governance Notice:** Passing automated CI and local regression tests does **not** constitute an independent security audit, qualified clinical faculty validation, medical education psychometric validation, physical VR hardware certification, or institutional approval.

---

## 1. Engineering Remediation Programme Summary (Phases 1–4)

All 14 engineering work packages in the Engineering Remediation Protocol v1.0 have been implemented on focused, single-purpose branches stacked cleanly above `main` (`cdbe602`):

| Phase | WP | Priority | GitHub Issue | Branch | Verified Commit | Engineering State |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| Prerequisite | **Security / CI** | P0 · Dependency | — | `fix/vite-critical-dependency-audit` (PR `#75`) | `c206df4` | Upgraded Vite to `6.4.6`, moved build tools to `devDependencies`, 0 npm audit vulnerabilities, 4/4 CI passing |
| Phase 1 | **WP-01** | P0 · Critical | `#52` | `fix/ws-session-authorization` (PR `#61`) | `1f62566` | Implemented & automated regression tests passing |
| Phase 1 | **WP-02** | P0 · Critical | `#53` | `fix/server-controlled-encounter-roles` (PR `#62`) | `9337cf9` | Implemented & automated regression tests passing |
| Phase 1 | **WP-03** | P0 · Critical | `#52` | `fix/websocket-exam-expiry` (PR `#63`) | `cd6789b` | Implemented & automated regression tests passing |
| Phase 1 | **WP-04** | P0 · Critical | `#54` | `fix/case-snapshot-fail-closed` (PR `#64`) | `3479717` | Implemented & automated regression tests passing |
| Phase 1 | **WP-05** | P0 · Critical | `#55` | `fix/unified-audit-integrity` (PR `#65`) | `dbd3043` | Implemented & automated regression tests passing |
| Phase 2 | **WP-06** | P0/P1 · Critical | `#56` | `fix/hospital-tenant-isolation` (PR `#66`) | `aafda7b` | Implemented & automated regression tests passing |
| Phase 2 | **WP-07** | P1 · Clinical | `#57` | `fix/clinical-case-consistency` (PR `#67`) | `ccf5d82` | Implemented & automated regression tests passing (faculty sign-off pending) |
| Phase 2 | **WP-08** | P1 · Clinical | `#58` | `fix/medication-intervention-safety` (PR `#68`) | `801d748` | Implemented & automated regression tests passing (clinician rule sign-off pending) |
| Phase 2 | **WP-09** | P1 · Assessment | `#59` | `fix/osce-evidence-integrity` (PR `#69`) | `d8ef345` | Implemented & automated regression tests passing (`formative_unvalidated`) |
| Phase 3 | **WP-10** | P2 · Technical | `#60` | `test/vr-device-compatibility` (PR `#70`) | `af0083e` | Software/mock verified; physical headset validation pending |
| Phase 3 | **WP-11** | P2 · Privacy/AI | `#60` | `fix/voice-ai-privacy` (PR `#71`) | `345b438` | Implemented & automated regression tests passing (provider DPA pending) |
| Phase 3 | **WP-12** | P2 · Operations | `#60` | `test/backup-restore` (PR `#72`) | `9e878f7` | Encrypted backup/restore & monitoring verified locally (staging drill pending) |
| Phase 3 | **WP-13** | P2 · UX/A11y | `#60` | `fix/frontend-accessibility-review` (PR `#73`) | `34545e5` | Automated checks & build passing (manual student/AT evaluation pending) |
| Phase 4 | **WP-14** | P1/P3 · Governance | — | `chore/documentation-reconciliation` (PR `#74`) | *(docs-only commit above `34545e5`)* | Authoritative spec, feature matrix, fresh test results, and release status reconciled |

See `docs/TEST_RESULTS.md` for freshly executed automated test counts, exact commands, and the Protocol Section 4 regression-test matrix against verified code commit `34545e5` (rebased onto `c206df4`).

---

## 2. Student Pilot Acceptance Checklist (Protocol Section 7)

**Formal Approval Count:** `0 of 12` independently certified for pilot release (**Not yet approved**).  
*Legend: `[ ]` = Required gate not yet independently certified/signed off.*

| # | Pilot Release Criterion | Formal Gate Status | Current Factual Basis |
| :--- | :--- | :--- | :--- |
| 1 | All P0 security defects fixed and independently reviewed | `[ ]` **PENDING INDEPENDENT REVIEW** | WP-01–WP-05 code & regression tests complete locally; independent security review not yet completed. |
| 2 | All P1 tenant-isolation and assessment defects resolved | `[ ]` **PENDING INDEPENDENT REVIEW** | WP-06–WP-09 code & regression tests complete locally; independent security & educational review pending. |
| 3 | Clinical faculty approve every scenario used in the pilot | `[ ]` **BLOCKED (NOT REVIEWED)** | All 12 built-in cases reconciled for consistency (`WP-07`), all remain `approval_status: "pending_faculty_review"`; medication rules (`WP-08`) require clinician approval. |
| 4 | No unresolved critical or high-severity security findings | `[ ]` **PENDING EXTERNAL AUDIT** | Known P0/P1 code defects remediated locally; independent security assessment / penetration test not yet performed. |
| 5 | Authentication, authorization and audit tests pass | `[ ]` **LOCAL PASS · CI/REVIEW PENDING** | Full local backend & frontend regression suites pass (`289/289` backend, `77/77` frontend); PRs `#61`–`#75` open for GitHub Actions CI and independent reviewer sign-off. |
| 6 | Backup and recovery successfully demonstrated | `[ ]` **LOCAL SYNTHETIC PASS · STAGING PENDING** | Encrypted SQLite backup & clean-environment restore verified locally (`WP-12`); off-host staging restore drill not yet executed. |
| 7 | Privacy and data-protection review completed | `[ ]` **BLOCKED (PENDING)** | Technical PHI screening, ephemeral audio (`audio_retained: false`), and log redaction implemented; formal DPO/privacy review & external AI/voice DPAs pending. |
| 8 | Physical device testing completed for the selected pilot hardware | `[ ]` **NOT RUN** | Desktop WebGL/mock WebXR checks pass; physical Meta Quest 2/3/3S / PICO 4 hardware testing and manual screen-reader (NVDA/VoiceOver) testing not yet run. |
| 9 | Student consent, privacy notice and pilot protocol approved | `[ ]` **BLOCKED (PENDING)** | Institutional sponsor, IRB/ethics determination, and student consent/notice package not yet signed. |
| 10 | Educator supervision and incident-response procedures established | `[ ]` **PENDING INSTITUTIONAL SIGN-OFF** | Technical runbook drafted (`docs/BACKUP_RECOVERY_AND_OPERATIONS.md`); operational staffing and institutional escalation sign-off pending. |
| 11 | Pilot environment isolated from production and real patient records | `[ ]` **NOT DEPLOYED** | No staging or pilot environment deployed yet; development/local verification only. |
| 12 | Formal release approval recorded | `[ ]` **NOT APPROVED** | Awaiting Phase 5 independent assurance and Phase 6 formal sign-off. |

---

## 3. Release Gates & Separate Approval Authority (Protocol Section 9)

No single developer may approve their own critical security changes or independently certify clinical, educational, or privacy readiness:

| Responsibility | Accountable Party | Current Status |
| :--- | :--- | :--- |
| Code implementation & automated regression suite | Development team | **Phases 1–4 implemented locally (PR push & CI next)** |
| Security architecture & independent review | Security lead / independent external assessor | **NOT PERFORMED (Release Blocker)** |
| Clinical correctness (12 cases & 20 formulary rules) | Qualified clinical faculty | **NOT REVIEWED (Release Blocker)** |
| Educational assessment validity & rubric governance | Medical education reviewers | **UNVALIDATED (`formative_unvalidated`)** |
| Privacy, data protection & AI/voice provider DPAs | Responsible institutional / privacy officers (DPO) | **PENDING (Release Blocker)** |
| Controlled pilot approval | Project owner (Bestie Companies Ltd) & participating institution | **NOT APPROVED** |

See `docs/PRODUCTION_RELEASE_GATE.md`, `docs/CLINICAL_FACULTY_VALIDATION_PACK.md`, `docs/INSTITUTIONAL_APPROVAL_PACK.md`, `docs/EXTERNAL_SECURITY_ASSESSMENT.md`, and `docs/STAGING_DEPLOYMENT_REHEARSAL.md` for mandatory sign-off packs.

---

## 4. Safe Use While Unapproved & Known Limitations

- **Permitted use right now:** Controlled local development, internal engineering/security code review, and supervised technical demonstrations using strictly fictional cases and synthetic accounts.
- **Prohibited use right now:** Unsupervised student cohorts, real patient-identifiable data (PHI), real clinical decision-making, high-stakes progression examinations, licensing, or competency certification.
- **Key unresolved platform limitations:**
  1. All **12** built-in fictional cases (`backend/cases/*.json`) remain `pending_faculty_review`; Kinyarwanda (`rw`) and French (`fr`) dialogue packs remain `draft_pending_native_clinical_review`.
  2. OSCE assessment rubric `osce-rubric-1.0.0` remains explicitly labelled `formative_unvalidated`.
  3. Zero photorealistic `.glb` patient or staff models are packaged in `public/models/manifest.json`; the 3D bay uses the procedural anatomical rig, and physical VR headsets (Quest 2/3/3S, PICO 4) are unverified on hardware.
  4. Institutional SSO fails closed (`HTTP 501`) pending verified OIDC/SAML exchange; MFA is not yet implemented.
  5. SQLite is used for local/development persistence; production scale requires PostgreSQL migration, external audit-chain anchoring, and off-host encrypted staging backups.
