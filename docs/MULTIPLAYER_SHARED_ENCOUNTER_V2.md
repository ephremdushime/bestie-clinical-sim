# Bestie Virtual Teaching Hospital — Multiplayer Shared Encounter Platform (v2.0)

## Executive Summary

Phase 7 of the Master Engineering Protocol resolves **TD-08** by implementing a **server-authoritative multiplayer encounter hub** (`backend/multiplayer_hub.py`) over the append-only cryptographic event ledger (`encounter_events`).

Prior to Phase 7, the collaboration WebSocket endpoint (`/ws/rooms/{room}`) was text-chat only, storing in-process socket arrays in memory, maintaining an empty message history, and lacking case state synchronization, clinical role boundaries, presence heartbeats, and reconnect catch-up capabilities.

Phase 7 replaces this ephemeral scaffold with a clinical-grade real-time collaboration architecture enabling $\ge 3$ concurrent learners per session room (e.g. Resuscitation Lead / Doctor, Triage Nurse, and Student Observer / Scribe) to collaborate simultaneously in virtual reality and on the web, with strict role-based permission enforcement, live vital signs and physiological synchronization, and monotonic sequence-based event replay.

---

## 1. Architectural Architecture & Principles

```
  +-----------------------------------------------------------------------------------+
  |                               WebSocket Clients                                   |
  |  [Dr. Jane (Doctor)]      [Nurse Sarah (Triage)]      [Student Bob (Observer)]     |
  +--------------------+-------------------+-----------------------+------------------+
                       |                   |                       |
                       +---------+---------+-----------------------+
                                 |  JSON frames: action | chat | ping | sync
                                 v
  +-----------------------------------------------------------------------------------+
  |                         backend/multiplayer_hub.py                                 |
  |                                                                                   |
  |   +---------------------------------------------------------------------------+   |
  |   |                  Role-Based Clinical Permission Firewall                  |   |
  |   |  - Doctor: examine, intervene, prescribe, order, triage, transfer, note   |   |
  |   |  - Triage Nurse: vitals, bedside nursing (oxygen/fluids/monitor), note,  |   |
  |   |                  eMAR administer. (PRESCRIBE & TRANSFER FORBIDDEN)        |   |
  |   |  - Observer: read-only presence, passive vitals, team chat                |   |
  |   |                  (CLINICAL MODIFICATIONS FORBIDDEN)                       |   |
  |   +-------------------------------------+-------------------------------------+   |
  |                                         | Allowed Actions                         |
  |                                         v                                         |
  |   +---------------------------------------------------------------------------+   |
  |   |             Simulation & Clinical Workflow Engines                        |   |
  |   |  - simulation.py (Physiology v2, vitals titration, exam findings)        |   |
  |   |  - clinical_rules.py (Allergies, contraindications, pregnancy)            |   |
  |   |  - hospital_workflows.py (eMAR, prescriptions, diagnostic queues)         |   |
  |   |  - department_transfers.py (23-department routing, transfers, SBAR)       |   |
  |   +-------------------------------------+-------------------------------------+   |
  |                                         | State Transition                        |
  |                                         v                                         |
  |   +---------------------------------------------------------------------------+   |
  |   |            Authoritative Encounter Ledger (encounter_events)              |   |
  |   |  - Monotonic per-session sequence (seq = 1..N)                            |   |
  |   |  - Cryptographic SHA-256 hash chaining (prev_hash -> event_hash)          |   |
  |   |  - SQLite immutability triggers (BEFORE UPDATE / DELETE ABORT)             |   |
  |   +-------------------------------------+-------------------------------------+   |
  |                                         | Atomic Commit                           |
  |                                         v                                         |
  |   +---------------------------------------------------------------------------+   |
  |   |              Real-Time WebSocket Fan-Out & Catch-Up Engine                |   |
  |   |  - Live broadcast: { type: "event", seq: N, event: ..., state: ... }     |   |
  |   |  - Catch-up sync: { type: "catchup", from_seq: K, events: [K+1..N] }     |   |
  |   |  - Active presence roster: { type: "presence", roster: [...] }             |   |
  |   +---------------------------------------------------------------------------+   |
  +-----------------------------------------------------------------------------------+
```

---

## 2. Encounter Role Permissions Matrix

Clinical collaboration in acute resuscitation demands clear professional boundaries. Phase 7 implements deterministic role-based authorization for all participants in an encounter:

| Clinical Role | Allowed Actions | Restricted / Prohibited Actions | Educational Rationale |
| :--- | :--- | :--- | :--- |
| **Doctor / Resus Lead** (`doctor`) | `examine`, `intervene`, `prescribe`, `order`, `triage`, `transfer`, `sbar`, `note`, `device`, `chat` | None (full clinical authority) | Resuscitation leader directs interventions, selects pharmacotherapy, orders diagnostics, and authorizes transfers. |
| **Triage / Bedside Nurse** (`triage_nurse`) | `examine` (vitals/observation), `intervene` (bedside nursing: oxygen, fluids, monitoring, vitals, positioning, suction), `order` (routine bedside tests), `triage`, `administer` (eMAR bedside administration), `note`, `sbar`, `chat` | `prescribe`, `transfer` | Nurses administer verified medication orders and manage bedside stabilization, but independent prescribing and department transfers require physician orders. |
| **Observer / Medical Student** (`observer`) | `chat`, passive vitals telemetry inspection, scene observation | `examine`, `intervene`, `prescribe`, `order`, `triage`, `transfer`, `administer`, `device` | Observers and junior scribes engage in team communication and review telemetry without compromising patient safety or interfering with active resuscitation. |

When a participant attempts an action outside their scope of practice, the hub immediately returns a structured error:
```json
{
  "type": "error",
  "code": "permission_denied",
  "action": "prescribe",
  "message": "Role 'triage_nurse' cannot initiate new prescriptions. Independent prescription requires physician order."
}
```
No ledger event is written, and no state change is broadcast.

---

## 3. Monotonic Sequence Catch-Up & Reconnection

In VR environments (Meta Quest 3, standalone headsets, mobile tablets), network drops and temporary sleep-mode disconnections are common. Bestie guarantees zero lost updates via monotonic sequence tracking:

1. **Sequence Numbering**: Every event committed to `encounter_events` receives a strictly increasing, gapless per-session integer sequence number (`seq = 1, 2, 3...`).
2. **Client State Tracking**: The client adapter tracks `lastMultiplayerSeq`.
3. **Catch-Up Synchronization**: Upon reconnection with a new single-use ticket, the client transmits:
   ```json
   { "type": "sync", "from_seq": 2 }
   ```
4. **Server Replay**: The hub queries `encounter_events WHERE session_id=? AND seq > 2 ORDER BY seq ASC` and returns:
   ```json
   {
     "type": "catchup",
     "session_id": 101,
     "from_seq": 2,
     "to_seq": 5,
     "events": [
       { "seq": 3, "event_type": "sim_examine", "payload": { ... } },
       { "seq": 4, "event_type": "sim_intervene", "payload": { ... } },
       { "seq": 5, "event_type": "prescription_created", "payload": { ... } }
     ],
     "state": { "vitals": { "HR": 92, "SpO2": 96 }, "done_interventions": ["oxygen", "salbutamol"] }
   }
   ```
   The client's local simulation state immediately catches up with full deterministic parity.

---

## 4. Multi-Tenant Room Isolation & Ticket Security

To prevent unauthorized cross-session eavesdropping or cross-institutional data leakage:
1. **Single-Use Scoped Tickets**: WebSocket connections require an ephemeral ticket issued by `POST /api/sessions/{sid}/ws-ticket` (or `POST /api/ws/tickets`), valid for 60 seconds and cryptographically consumed upon WebSocket handshake.
2. **Tenant Scoping**: The issuing logic validates that the requesting user's `institution_id` matches the session's `institution_id`. Cross-institutional connection attempts are rejected with `403 Forbidden`.
3. **Room Partitioning**: Sockets are partitioned strictly into `session-{session_id}` namespaces; broadcast events are never leaked across sessions.

---

## 5. Bidirectional REST & WebSocket Synchronization

The platform supports hybrid workflows where learners interact via REST endpoints (e.g. standard Web UI or API automation) while peers participate in VR over WebSockets.

Whenever any REST endpoint (e.g. `POST /api/sessions/{sid}/examine`, `POST /api/sessions/{sid}/intervene`, `POST /api/sessions/{sid}/prescriptions`) appends an event via `save_event()`, `multiplayer_hub.hub.notify_ledger_event_sync()` dispatches a background task to the active event loop, instantly transmitting the canonical event frame to all connected WebSocket room participants.

---

## 6. Verification Evidence

### Pytest Integration Test Suite (`tests/test_multiplayer_shared_encounter.py`):
- `test_multiplayer_ticket_authentication_and_tenant_isolation`: PASSED
- `test_multiplayer_concurrent_learners_joined_and_presence`: PASSED ($\ge 3$ concurrent peers: Doctor, Triage Nurse, Observer)
- `test_multiplayer_role_permission_enforcement`: PASSED (Nurse prescription rejection, Observer modification rejection)
- `test_multiplayer_realtime_clinical_fanout_and_vitals_sync`: PASSED (Doctor intervention fan-out to all peers)
- `test_multiplayer_nurse_triage_and_team_chat`: PASSED (Nurse triage and team chat broadcast)
- `test_multiplayer_reconnection_catchup_replay`: PASSED (Dropped peer reconnects, requests catch-up, replays missed sequence)
- `test_multiplayer_heartbeat_ping_pong`: PASSED (Ping/pong keepalive)
- `test_multiplayer_rest_to_websocket_synchronization`: PASSED (REST action live fan-out to WebSocket peers)

**Result:** 8/8 tests passed in 62.83s.

### Frontend Unit Test Suite (`src/vr/clinical/adapter.test.js`):
- `ClinicalAdapter multiplayer encounter: ticket, presence roster, event sync and actions (Phase 7 / TD-08)`: PASSED.
- 33/33 tests passed in 15.4s.
