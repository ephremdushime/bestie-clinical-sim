# Test Results — Bestie Clinical Sim (WP0–WP7 Modernization Programme)

## Verified Branch Summary

- **Feature branch:** `feat/modernization-hardening` (`main` untouched at `4f019d7`)
- **Latest verified code commit prior to WP7 doc reconciliation:** `8cf1fc6`
- **Prior baseline CI run (pre-remediation):** https://github.com/ephremdushime/bestie-clinical-sim/actions/runs/45083682863 (had VR canvas & live-E2E selector/auth failures — remediated across WP1–WP6; push PR to trigger fresh GitHub Actions CI + Docker container validation)

---

## 1. Automated Verification Results (Directly Executed)

| Check | Exact Command | Result | Scope & Limitations |
| :--- | :--- | :--- | :--- |
| Python syntax check | `.\.venv\Scripts\python.exe -m compileall -q backend tests scripts` | **PASS** (exit 0) | All Python modules compile cleanly |
| Full backend regression suite (all 37 test files) | `.\.venv\Scripts\python.exe -m pytest -q` | **PASS — 221/221 passed** (`234.24s`, 0 app deprecation warnings) | Identity, auth, RBAC, multi-tenancy, onboarding/invites/resets, fail-closed SSO `501`, respiratory journey, Case Factory 2.0, physiology v2, OSCE rubric, hospital workflows, WebSocket tickets, observability/redaction, backup/DR, and fail-closed release gate assertions |
| Frontend unit tests | `npm.cmd run test:unit` | **PASS — 49/49 passed** (`15.58s`) | `api.js` timeout/retry/401/202 contract, `ClinicalAdapter`, `VoiceController`, `StethoscopeAudio`, `DigitalHumanController`, `VrProfiler`, WCAG accessibility helpers |
| Frontend production build | `npm.cmd run build` | **PASS** (`6.70s`–`15.83s`, 79 modules) | `roles-*.js` reduced `94.8%` (`586.94 kB` → `30.48 kB`), `App-*.js` reduced `60.6%` (`198.81 kB` → `78.25 kB`) via `React.lazy` role chunks; `VRApp-*.js` strictly isolated |
| Full headless Playwright browser suite (all 5 specs) | `npx.cmd playwright test --reporter=list` | **PASS — 19/19 passed** (`1.2m`) | Auth/onboarding/recovery, 7 viewports (`320px`–`1440px`) zero horizontal overflow, collapsible mobile drawer, learner practice & exam workflows, patient diversity, **and VR bedside procedures & RBAC (`2/2` PASS on software WebGL)** |
| Live-backend Playwright E2E (real uvicorn + PBKDF2-310k + built `dist/`) | `$env:BACKEND_PORT='8010'; npx.cmd playwright test --config=playwright.backend.config.js --reporter=list` | **PASS — 3/3 passed** (`1.7m`) | Medical student live login + reload + practice encounter; Educator exam creation + hidden-case student submission; Hospital overview + bedside pharmacy eMAR + Institutional Admin isolation |
| Local isolated SQLite backup & 8-step DR restore drill | `scripts/backup_database.py` + `scripts/disaster_recovery_check.py` (synthetic DB) | **PASS — 8/8 steps** (`< 1s`, `602,112` bytes, SHA-256 `c908862e3eba...b209`, 0 FK violations) | Local synthetic DB only; **not** a substitute for off-host encrypted staging restore drill |
| Production npm audit | `npm.cmd audit --omit=dev --json` | **0 critical**, 1 high, 1 moderate (`vite@5.4.14` / `esbuild <=0.24.2`) | Dev-server-only packages (not executed in Nginx static runtime); patch upgrade tracked in risk register |
| Docker container build & `nginx -t` | Local Docker Desktop inactive during verification | **NOT RUN LOCALLY** | Validate via GitHub Actions `container-validation` job on PR push |

---

## 2. Measured Performance Benchmarks (WP7.3)

Measured on `2026-11-26` against live single-worker `uvicorn` (`SQLite`, `PBKDF2-HMAC-SHA256 310,000 iterations`) and `vite preview` serving the production `dist/` bundle in headless Chrome:

| Metric | Initial Target | Measured (Desktop Local `1280×800`) | Measured (Mobile `390×844`, Fast 3G `1.6 Mbps / 150 ms RTT`) | Target Status |
| :--- | :--- | :--- | :--- | :--- |
| Authentication API (`POST /api/auth/login`, n=10) | p50 `< 500 ms` / p95 `< 1000 ms` | **p50 `251.7 ms` / p95 `292.1 ms`** | Same backend API (+RTT) | **MET** (local CPU) |
| Session restoration API (`GET /api/auth/me`, n=20) | p95 `< 1000 ms` | **p50 `8.4 ms` / p95 `11.2 ms`** | Same backend API (+RTT) | **MET** |
| Authenticated shell visible (`header.topbar`, n=3) | `< 1500 ms` | **p50 `781.5 ms` / p95 `893.3 ms`** | **p50 `1669.3 ms` / p95 `1880.8 ms`** | **MET desktop** / **EXCEEDED on 3G** (+169 ms p50) |
| First useful dashboard (`respiratory-severe-001` CTA, n=3) | `< 2500 ms` | **p50 `843.6 ms` / p95 `967.7 ms`** | **p50 `1745.9 ms` / p95 `1955.0 ms`** | **MET (Desktop & 3G)** |
| Cached in-app navigation (`Clinical Cases` ↔ `My Portfolio`, n=10) | `< 300 ms` | **p50 `114.3 ms`** (p95 `486.3 ms` on cold portfolio fetch) | **p50 `511.6 ms` / p95 `677.6 ms`** (drawer toggle + live portfolio refetch over 150 ms RTT) | **MET desktop p50** / **EXCEEDED on 3G** |

---

## 3. What These Results Do NOT Prove

Automated tests, local benchmarks, and synthetic DR drills do **not** establish:
- Independent clinical faculty validation of the 12 built-in cases, scoring rubrics, or Kinyarwanda/French draft translations (`Gate 1 — BLOCKED`).
- Institutional sponsor, IRB/ethics, or Data Protection Officer authorization (`Gate 2 — BLOCKED`).
- Institution-controlled HTTPS staging deployment, off-host encrypted backup/restore, centralized alerting, or load capacity under concurrent university cohorts (`Gate 3 — NOT RUN`).
- An independent third-party penetration test or security certification (`Gate 4 — NOT PERFORMED`).
- Physical Meta Quest 2/3 standalone VR headset performance or manual screen-reader accessibility certification.

See `docs/PRODUCTION_RELEASE_GATE.md` and `RELEASE_STATUS.md` for mandatory external gates before student cohort deployment.
