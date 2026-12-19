# Backup, Recovery, Operational Monitoring & Incident Response Runbook (WP-12)

**Protocol Reference:** Bestie Clinical Sim — Engineering Remediation Protocol (WP-12 · Issue `#60`)  
**Scope:** Pilot and pre-production operational readiness for `ephremdushime/bestie-clinical-sim`.

---

## 1. Recovery Objectives (RPO & RTO)

| Environment | Recovery Point Objective (RPO) | Recovery Time Objective (RTO) | Backup Cadence | Off-Host Retention |
| :--- | :--- | :--- | :--- | :--- |
| **Supervised Student Pilot** | ≤ 1 hour | ≤ 2 hours | Hourly encrypted SQLite online snapshot (`scripts/backup_database.py --encrypt`) + immediate off-host object-storage copy | 30 days encrypted immutable retention |
| **Institutional Production (Target)** | ≤ 15 minutes | ≤ 30 minutes | Managed PostgreSQL PITR / WAL archiving + daily encrypted full snapshots | 90 days encrypted off-region retention |

---

## 2. Encrypted Backup & Clean-Environment Restore Procedures

### 2.1 Credential & Database Access Controls
- **Zero Secrets in Source Control:** `.env`, `.env.*`, `*.db`, `*.sqlite*`, `*.enc`, and `*.key` are gitignored and verified absent from tracked git history.
- **Backup Key Isolation:** `BACKUP_ENCRYPTION_KEY` (minimum 16 high-entropy characters; recommended 32+ random bytes) and `AUDIT_SIGNING_SECRET` / `AUDIT_SIGNING_KEY_FILE` must be provisioned via a separate secrets manager or restricted `0600` host key file outside the database volume and repository.
- **Database File Access:** SQLite database and backup directories must enforce `0700` directory and `0600` file permissions owned exclusively by the dedicated application service user.

### 2.2 Creating an Encrypted Backup
```bash
export CLINICAL_SIM_DB=/var/lib/bestie/clinical_sim.db
python scripts/backup_database.py --output-dir /var/backups/bestie --encrypt --key-file /etc/bestie/backup.key
```
Output:
- `clinical_sim_<UTC_TIMESTAMP>.sqlite3.enc` (authenticated encrypted backup; `AES-256-GCM` when `cryptography` is installed or `PBKDF2-HMAC-SHA256-CTR-ETM` Encrypt-then-MAC fallback).
- `clinical_sim_<UTC_TIMESTAMP>.manifest.json` (plaintext SHA-256, ciphertext SHA-256, algorithm, `PRAGMA integrity_check == ok`; contains zero key material).

### 2.3 Clean-Environment Restore & Integrity Verification
```bash
python scripts/backup_database.py \
  --restore /var/backups/bestie/clinical_sim_<TS>.sqlite3.enc \
  --manifest /var/backups/bestie/clinical_sim_<TS>.manifest.json \
  --target-db /var/lib/bestie-restored/clinical_sim.db \
  --key-file /etc/bestie/backup.key
```
Then run the automated disaster recovery drill (`scripts/disaster_recovery_check.py --db-path /var/lib/bestie-restored/clinical_sim.db`) verifying:
1. `PRAGMA integrity_check == ok` and `0` foreign key violations.
2. Unified cryptographic audit chain (`audit_service.verify_unified_audit_chain`) valid with zero unhashed or altered entries.
3. Encounter event ledger SHA-256 chains valid across all sessions.
4. OSCE evaluation reproducibility against frozen `osce_evidence_bundles` and immutable `osce_rubric_versions`.
5. Zero cross-tenant leakage or NULL-tenant operational exposure.

### 2.4 Scheduled Restore Testing Cadence
- **Automated CI / Pre-Release:** `tests/test_wp12_backup_restore_and_operations.py` and `tests/test_disaster_recovery.py` verify full encrypted backup + clean-environment restore on every change.
- **Operational Pilot Cadence:** Run a clean-environment restore drill weekly against an isolated staging host and record RPO/RTO elapsed time.

---

## 3. Operational Security Monitoring & Log Redaction

Structured JSON logs (`backend/core/observability.py`) emit correlation-ID tagged events while redacting passwords, bearer tokens, session tokens, WebSocket tickets, API keys, signing keys, backup keys, audio/transcript payloads, and learner emails/names:

| Signal | Structured Event / Metric | Alert Trigger (Pilot) | Immediate Response |
| :--- | :--- | :--- | :--- |
| **Failed Authentication / Authorization** | `auth_access_denied` · `auth_failures_total` | ≥ 15 events in 5 min or spike from single IP/account | Inspect `audit_events` for credential stuffing or privilege probing; lock affected accounts if compromised. |
| **WebSocket Failures / Rejections** | `websocket_failure` · `ws_failures_total` | ≥ 10 rejections in 5 min | Check origin headers, expired tickets, revoked collaborator tokens, or proxy timeout misconfiguration. |
| **Abnormal Session Activity** | `abnormal_session_activity` · `abnormal_session_activity_total` | Any role-escalation attempt, cross-tenant override, exam-timer tampering, or snapshot corruption | Freeze affected exam session, preserve logs/audit chain, escalate to security lead and academic coordinator. |
| **Server Errors / High Latency** | `http_server_error` / `http_slow_request` · `errors_5xx_total` | ≥ 5 HTTP 5xx in 5 min | Inspect stack trace/request ID, verify DB lock health, roll back faulty deploy if triggered post-release. |

Authorized administrators can inspect live non-PII counters via `GET /api/admin/operational-metrics`.

---

## 4. Incident Response Procedure

1. **Detect & Triage (0–15 min):** Confirm alert via structured logs (`X-Request-ID`), `GET /api/admin/operational-metrics`, and `GET /api/admin/audit-logs/verify` (WP-05 unified chain check). Classify severity (Sev-1: security breach / audit tamper / data corruption; Sev-2: pilot outage / exam timer disruption; Sev-3: non-blocking voice/UI degradation).
2. **Contain (15–30 min):** Pause affected examinations, revoke compromised user sessions/tokens, isolate affected host/container, and capture a read-only forensic snapshot before modifying state.
3. **Eradicate & Recover:** Restore from the latest verified encrypted backup into a clean environment (Section 2.3), rotate affected `AUDIT_SIGNING_SECRET` / `BACKUP_ENCRYPTION_KEY` / external provider API keys, and verify audit + ledger chains.
4. **Communicate & Post-Incident Review:** Notify the Project Owner (Bestie Companies Ltd), institutional pilot coordinator, and privacy officer within institutional SLA timelines; document root cause, affected sessions (without real patient data), and regression tests prior to resuming pilot access.
