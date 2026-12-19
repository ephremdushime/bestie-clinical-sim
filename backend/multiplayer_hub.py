"""Server-authoritative multiplayer encounter hub over the append-only event ledger.

Phase 7 (Part VIII Section 11) of the Bestie Virtual Teaching Hospital engineering protocol.
Resolves TD-08: replaces text-only in-memory websocket chat with real synchronized clinical state,
role-based clinical permissions, active peer presence, and monotonic event catch-up on reconnection.

Design principles:
  1. Server Authority: The backend server is the sole clinical source of truth. Clients never
     decide patient physiology, vitals, or clinical outcomes; they submit clinical actions
     and receive canonical ledger-backed broadcasts.
  2. Role Permissions: In a multi-learner clinical encounter (>=3 concurrent participants),
     each learner claims or is assigned a clinical role:
       - 'doctor' (Resuscitation Lead / Physician): full clinical authority (examine, intervene,
         prescribe, order investigations, hospital transfer, SBAR handover, clinical notes).
       - 'triage_nurse' (Bedside / Triage Nurse): vital signs, bedside observations, triage
         acuity scoring, bedside nursing interventions (oxygen, monitoring, fluids), eMAR
         medication administration, nursing notes. FORBIDDEN from prescribing new medications
         or authorizing hospital transfers without a doctor.
       - 'observer' (Medical Student / Observer / Scribe): passive presence, telemetry inspection,
         team chat. FORBIDDEN from mutating clinical orders or interventions.
  3. Real-Time Event Fan-Out: Every valid clinical action is atomically committed to the
     append-only encounter ledger (encounter_events) with an increasing per-session sequence
     number (seq), and immediately broadcast to all connected WebSocket peers in the room.
  4. Monotonic Catch-Up: Clients track their last-seen sequence number (last_seq). On reconnect
     or synchronization request, the hub streams all missed ledger events where seq > last_seq,
     guaranteeing zero lost updates across network drops.
  5. Multi-Tenant Room Isolation: Rooms are strictly isolated by session ID and institution.
     Ticket-based authentication verifies tenant boundaries before WebSocket admission.
"""
from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

from fastapi import WebSocket, WebSocketDisconnect

import clinical_rules
import encounter_ledger
import encounter_roles
import exam_integrity
import session_authorization
import simulation
import snapshot_validator

logger = logging.getLogger("multiplayer_hub")

VALID_ENCOUNTER_ROLES = set(encounter_roles.VALID_ENCOUNTER_ROLES)
ENCOUNTER_ROLE_PERMISSIONS = encounter_roles.ENCOUNTER_ROLE_CAPABILITIES
ROLE_FORBIDDEN_RATIONALE = encounter_roles.ROLE_FORBIDDEN_RATIONALE


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def resolve_encounter_role(user_account_role: str, role_claim: str | None = None) -> str:
    """Server-derived encounter role resolution (WP-02): ignores client `role_claim`, deny-by-default."""
    role = encounter_roles.default_encounter_role_for_account(user_account_role)
    if role == "platform_admin_only":
        raise PermissionError(f"Account role '{user_account_role}' is not permitted to hold a clinical encounter role.")
    return role


def can_perform_action(
    encounter_role: str,
    action: str,
    *,
    account_role: str | None = None,
) -> tuple[bool, str | None]:
    """Deny-by-default encounter capability check backed by encounter_roles."""
    return encounter_roles.can_perform_encounter_action(
        encounter_role, action, account_role=account_role
    )


@dataclass
class Participant:
    user_id: str
    display_name: str
    user_role: str
    encounter_role: str
    institution_id: str | None
    joined_at: str
    last_heartbeat: float = field(default_factory=time.monotonic)
    last_seq: int = 0
    auth_session_hash: str | None = None
    access_kind: str = "owner"
    allow_history_access: bool = False
    min_allowed_seq: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "user_id": self.user_id,
            "display_name": self.display_name,
            "user_role": self.user_role,
            "encounter_role": self.encounter_role,
            "institution_id": self.institution_id,
            "joined_at": self.joined_at,
            "online": True,
        }


class EncounterRoom:
    """Manages connected clients, role assignments, and event broadcasting for one session."""

    def __init__(self, session_id: int):
        self.session_id = session_id
        self.participants: dict[WebSocket, Participant] = {}
        self.lock = asyncio.Lock()
        self.created_at = utc_now()
        self.last_activity = time.monotonic()

    def add_connection(self, ws: WebSocket, participant: Participant) -> None:
        self.participants[ws] = participant
        self.last_activity = time.monotonic()

    def remove_connection(self, ws: WebSocket) -> Participant | None:
        p = self.participants.pop(ws, None)
        self.last_activity = time.monotonic()
        return p

    def get_participant(self, ws: WebSocket) -> Participant | None:
        return self.participants.get(ws)

    def get_roster(self) -> list[dict[str, Any]]:
        seen: dict[str, dict[str, Any]] = {}
        for p in self.participants.values():
            seen[p.user_id] = p.to_dict()
        return list(seen.values())

    async def broadcast(self, message: dict[str, Any], exclude_ws: WebSocket | None = None) -> None:
        stale: list[WebSocket] = []
        for ws in list(self.participants.keys()):
            if ws is exclude_ws:
                continue
            try:
                await ws.send_json(message)
            except Exception:
                stale.append(ws)
        for dead_ws in stale:
            self.remove_connection(dead_ws)


class MultiplayerHub:
    """Global manager of active encounter rooms and cross-client event synchronization."""

    def __init__(self):
        self._rooms: dict[int, EncounterRoom] = {}
        self._lock = asyncio.Lock()
        self.main_loop: asyncio.AbstractEventLoop | None = None

    def get_or_create_room(self, session_id: int) -> EncounterRoom:
        if session_id not in self._rooms:
            self._rooms[session_id] = EncounterRoom(session_id)
        return self._rooms[session_id]

    def get_room(self, session_id: int) -> EncounterRoom | None:
        return self._rooms.get(session_id)

    def get_roster(self, session_id: int) -> list[dict[str, Any]]:
        room = self.get_room(session_id)
        return room.get_roster() if room else []

    async def disconnect_user(self, session_id: int, user_id: str, *, reason: str = "Authorization revoked.") -> int:
        """Immediately disconnect all active WebSockets for a revoked user in a session room."""
        room = self.get_room(session_id)
        if not room:
            return 0
        targets = [ws for ws, p in list(room.participants.items()) if p.user_id == user_id]
        for ws in targets:
            try:
                await ws.send_json({"type": "error", "code": "authorization_revoked", "message": reason})
            except Exception:
                pass
            try:
                await ws.close(code=1008)
            except Exception:
                pass
            room.remove_connection(ws)
        return len(targets)

    def disconnect_user_sync(self, session_id: int, user_id: str, *, reason: str = "Authorization revoked.") -> None:
        room = self.get_room(session_id)
        if not room or not room.participants:
            return
        try:
            loop = self.main_loop or asyncio.get_running_loop()
            if loop and loop.is_running():
                asyncio.run_coroutine_threadsafe(
                    self.disconnect_user(session_id, user_id, reason=reason), loop
                )
        except Exception:
            pass

    async def broadcast_to_room(
        self, session_id: int, message: dict[str, Any], exclude_ws: WebSocket | None = None
    ) -> None:
        room = self.get_room(session_id)
        if room:
            await room.broadcast(message, exclude_ws=exclude_ws)

    def notify_ledger_event_sync(
        self,
        session_id: int,
        entry: dict[str, Any],
        state: dict[str, Any] | None = None,
        actor: dict[str, Any] | None = None,
    ) -> None:
        """Called from synchronous REST routes to fan out ledger events to connected WebSocket clients."""
        room = self.get_room(session_id)
        if not room or not room.participants:
            return

        frame = {
            "type": "event",
            "seq": entry.get("seq", 0),
            "event_id": entry.get("event_id"),
            "event_type": entry.get("event_type"),
            "actor": actor
            or {
                "user_id": entry.get("actor_user_id"),
                "role": entry.get("actor_role"),
                "encounter_role": entry.get("actor_role"),
                "display_name": "Clinician",
            },
            "event": entry.get("payload", entry),
            "state": state,
            "created_at": entry.get("created_at") or utc_now(),
        }

        try:
            loop = self.main_loop or asyncio.get_running_loop()
            if loop and loop.is_running():
                asyncio.run_coroutine_threadsafe(room.broadcast(frame), loop)
        except Exception:
            pass

    async def handle_session_websocket(
        self,
        ws: WebSocket,
        session_id: int,
        principal: dict[str, Any],
        db_factory: Callable[[], sqlite3.Connection],
    ) -> None:
        """Handle lifecycle and command loop of a WebSocket connection for an encounter room."""
        try:
            self.main_loop = asyncio.get_running_loop()
        except RuntimeError:
            pass

        # WP-02: Never trust client-supplied role_claim. Resolve authoritative encounter role from DB.
        admit_db = db_factory()
        try:
            try:
                encounter_role = encounter_roles.resolve_authoritative_encounter_role(
                    admit_db, session_id=session_id, user=principal
                )
            except PermissionError:
                await ws.close(code=1008)
                return

            admit_decision = session_authorization.authorize_session_access(
                admit_db,
                user=principal,
                session_id=session_id,
                channel="websocket",
                require_active=True,
                auth_session_hash=principal.get("auth_session_hash"),
                encounter_role=encounter_role,
            )
            exam_check = None
            if admit_decision.session_row is not None:
                exam_check = exam_integrity.validate_examination_state(
                    admit_db,
                    session_row=admit_decision.session_row,
                    actor=principal,
                    stage="reconnect",
                    channel="websocket",
                    action_name="ws_connect",
                )
                if not exam_check.allowed:
                    admit_db.commit()
        finally:
            admit_db.close()

        if not admit_decision.allowed or (exam_check is not None and not exam_check.allowed):
            from core.observability import record_ws_failure
            reason = admit_decision.code if not admit_decision.allowed else (exam_check.code if exam_check else "ws_denied")
            record_ws_failure(reason, session_id=session_id, code=reason)
            await ws.close(code=1008)
            return

        participant = Participant(
            user_id=principal["user_id"],
            display_name=principal.get("display_name") or "Participant",
            user_role=principal.get("role", "learner"),
            encounter_role=encounter_role,
            institution_id=principal.get("institution_id"),
            joined_at=utc_now(),
            last_heartbeat=time.monotonic(),
            auth_session_hash=principal.get("auth_session_hash"),
            access_kind=admit_decision.access_kind,
            allow_history_access=admit_decision.allow_history_access,
            min_allowed_seq=admit_decision.min_allowed_seq,
        )

        room = self.get_or_create_room(session_id)
        await ws.accept()
        room.add_connection(ws, participant)

        db = db_factory()
        try:
            try:
                snapshot = get_session_snapshot(db, session_id)
            except snapshot_validator.SnapshotIntegrityError as exc:
                await ws.send_json({
                    "type": "error",
                    "code": exc.code,
                    "message": exc.detail,
                })
                await ws.close(code=1008)
                return
            s_row = db.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
            exam_timer = exam_integrity.compute_exam_timer(db, s_row) if s_row else {"is_exam": False}
            exam_timer_public = {k: v for k, v in exam_timer.items() if k != "exam_row"}
        finally:
            db.close()

        # Send initial joined handshake with current room snapshot (never dumps historical events)
        await ws.send_json({
            "type": "joined",
            "session_id": session_id,
            "user_id": participant.user_id,
            "display_name": participant.display_name,
            "encounter_role": participant.encounter_role,
            "current_seq": snapshot.get("current_seq", 0),
            "allow_history_access": participant.allow_history_access,
            "min_allowed_seq": participant.min_allowed_seq,
            "exam_timer": exam_timer_public,
            "roster": room.get_roster(),
            "state": snapshot.get("state"),
            "patient": snapshot.get("patient"),
            "location": snapshot.get("location"),
        })

        # Broadcast peer presence to all other peers in the room
        await room.broadcast(
            {
                "type": "presence",
                "event": "peer_joined",
                "user_id": participant.user_id,
                "display_name": participant.display_name,
                "encounter_role": participant.encounter_role,
                "roster": room.get_roster(),
            },
            exclude_ws=ws,
        )

        # Message loop
        try:
            while True:
                data = await ws.receive_json()
                if not isinstance(data, dict):
                    await ws.send_json({"type": "error", "code": "bad_request", "message": "Frame must be a JSON object."})
                    continue

                msg_type = data.get("type", "")

                if msg_type == "leave":
                    break

                # Immediately enforce revocation, session expiry, collaborator removal, and authoritative role
                recheck_db = db_factory()
                try:
                    user_ctx = {
                        "user_id": participant.user_id,
                        "institution_id": participant.institution_id,
                        "role": participant.user_role,
                        "display_name": participant.display_name,
                    }
                    try:
                        live_role = encounter_roles.resolve_authoritative_encounter_role(
                            recheck_db, session_id=session_id, user=user_ctx
                        )
                    except PermissionError:
                        live_role = "platform_admin_only"
                    participant.encounter_role = live_role

                    live_decision = session_authorization.authorize_session_access(
                        recheck_db,
                        user=user_ctx,
                        session_id=session_id,
                        channel="websocket",
                        require_active=True,
                        auth_session_hash=participant.auth_session_hash,
                        encounter_role=live_role,
                    )
                    frame_exam_check = None
                    if live_decision.session_row is not None and live_decision.session_row.get("mode") == "exam":
                        frame_stage = "clinical_action" if msg_type == "action" else "reconnect"
                        frame_exam_check = exam_integrity.validate_examination_state(
                            recheck_db,
                            session_row=live_decision.session_row,
                            actor=user_ctx,
                            stage=frame_stage,
                            channel="websocket",
                            action_name=str(data.get("action") or msg_type),
                        )
                        if not frame_exam_check.allowed:
                            recheck_db.commit()
                finally:
                    recheck_db.close()

                if frame_exam_check is not None and not frame_exam_check.allowed:
                    try:
                        await ws.send_json({
                            "type": "error",
                            "code": frame_exam_check.code,
                            "message": frame_exam_check.reason,
                            "time_expired": frame_exam_check.time_expired,
                        })
                    except Exception:
                        pass
                    try:
                        await ws.close(code=1008)
                    except Exception:
                        pass
                    break

                if not live_decision.allowed:
                    try:
                        await ws.send_json({
                            "type": "error",
                            "code": live_decision.code,
                            "message": live_decision.reason,
                        })
                    except Exception:
                        pass
                    try:
                        await ws.close(code=1008)
                    except Exception:
                        pass
                    break

                # WP-02: Explicitly block any client-sent role change / escalation frame
                if msg_type in ("set_role", "claim_role", "change_role", "assign_role") or (
                    ("role_claim" in data and data.get("role_claim") not in (None, "", participant.encounter_role))
                    or ("encounter_role" in data and data.get("encounter_role") not in (None, "", participant.encounter_role))
                ):
                    from core.observability import record_abnormal_session_activity
                    record_abnormal_session_activity(
                        "ws_role_escalation_attempt",
                        session_id=session_id,
                        detail=f"Attempted role modification via '{msg_type}'",
                    )
                    audit_db = db_factory()
                    try:
                        encounter_roles.check_client_role_claim_attempt(
                            audit_db,
                            session_id=session_id,
                            user=user_ctx,
                            client_role_claim=str(
                                data.get("role_claim") or data.get("encounter_role") or data.get("role") or msg_type
                            ),
                            resolved_role=participant.encounter_role,
                        )
                        audit_db.commit()
                    finally:
                        audit_db.close()
                    await ws.send_json({
                        "type": "error",
                        "code": "role_escalation_forbidden",
                        "message": "Encounter roles are server-controlled and cannot be modified via WebSocket messages.",
                    })
                    continue

                participant.allow_history_access = live_decision.allow_history_access
                participant.min_allowed_seq = live_decision.min_allowed_seq

                if msg_type == "ping" or msg_type == "heartbeat":
                    participant.last_heartbeat = time.monotonic()
                    await ws.send_json({"type": "pong", "timestamp": utc_now()})
                    continue

                if msg_type == "sync" or msg_type == "catchup":
                    try:
                        from_seq = int(data.get("from_seq") if data.get("from_seq") is not None else (data.get("last_seq") or 0))
                    except (TypeError, ValueError):
                        await ws.send_json({"type": "error", "code": "bad_request", "message": "from_seq must be an integer."})
                        continue
                    if from_seq < 0:
                        from_seq = 0
                    sync_db = db_factory()
                    try:
                        hist_decision = session_authorization.authorize_session_access(
                            sync_db,
                            user={
                                "user_id": participant.user_id,
                                "institution_id": participant.institution_id,
                                "role": participant.user_role,
                                "display_name": participant.display_name,
                            },
                            session_id=session_id,
                            channel="websocket",
                            require_active=True,
                            requested_from_seq=from_seq,
                            auth_session_hash=participant.auth_session_hash,
                        )
                        if not hist_decision.allowed:
                            await ws.send_json({
                                "type": "error",
                                "code": hist_decision.code,
                                "message": hist_decision.reason,
                                "min_allowed_seq": hist_decision.min_allowed_seq,
                            })
                            continue
                        events = get_catchup_events(sync_db, session_id, from_seq=from_seq)
                        snap = get_session_snapshot(sync_db, session_id)
                    finally:
                        sync_db.close()

                    await ws.send_json({
                        "type": "catchup",
                        "session_id": session_id,
                        "from_seq": from_seq,
                        "to_seq": snap.get("current_seq", 0),
                        "events": events,
                        "state": snap.get("state"),
                        "roster": room.get_roster(),
                    })
                    continue

                if msg_type == "chat":
                    text = str(data.get("text", "")).strip()
                    if not text:
                        await ws.send_json({"type": "error", "code": "bad_request", "message": "Chat text is required."})
                        continue
                    if len(text) > 1200:
                        await ws.send_json({"type": "error", "code": "bad_request", "message": "Chat exceeds 1200 chars."})
                        continue

                    chat_frame = {
                        "type": "chat",
                        "session_id": session_id,
                        "user_id": participant.user_id,
                        "display_name": participant.display_name,
                        "role": participant.encounter_role,
                        "text": text,
                        "timestamp": utc_now(),
                    }
                    await room.broadcast(chat_frame)
                    continue

                if msg_type == "action":
                    action_name = str(data.get("action", "")).strip()
                    payload = data.get("payload") or {}
                    if not isinstance(payload, dict):
                        payload = {}

                    allowed, rationale = can_perform_action(
                        participant.encounter_role,
                        action_name,
                        account_role=participant.user_role,
                    )
                    if not allowed:
                        await ws.send_json({
                            "type": "error",
                            "code": "permission_denied",
                            "message": rationale,
                            "action": action_name,
                        })
                        continue

                    # Execute server-authoritative clinical action
                    action_db = db_factory()
                    try:
                        from identity import LEARNER_ROLES, write_audit_event
                        import osce_engine
                        if participant.user_role in LEARNER_ROLES:
                            locked, lock_reason = osce_engine.is_assessment_evidence_finalized(action_db, session_id)
                            if locked:
                                from core.observability import record_abnormal_session_activity
                                record_abnormal_session_activity(
                                    "finalized_evidence_ws_edit_attempt",
                                    session_id=session_id,
                                    detail=f"Blocked post-finalization WS action '{action_name}'",
                                )
                                write_audit_event(
                                    action_db,
                                    actor_user_id=participant.user_id,
                                    institution_id=participant.institution_id,
                                    action="assessment.finalized_evidence_edit_denied",
                                    resource_type="session",
                                    resource_id=str(session_id),
                                    outcome="denied",
                                    metadata_json=json.dumps({"channel": "websocket", "action": action_name, "reason": lock_reason}),
                                )
                                action_db.commit()
                                await ws.send_json({
                                    "type": "error",
                                    "code": "assessment_evidence_finalized",
                                    "message": lock_reason,
                                    "action": action_name,
                                })
                                continue
                        result = execute_authoritative_action(
                            action_db,
                            session_id=session_id,
                            participant=participant,
                            action=action_name,
                            payload=payload,
                        )
                        action_db.commit()
                    except snapshot_validator.SnapshotIntegrityError as exc:
                        await ws.send_json({
                            "type": "error",
                            "code": exc.code,
                            "message": exc.detail,
                            "action": action_name,
                        })
                        await ws.close(code=1008)
                        break
                    except Exception as exc:
                        action_db.rollback()
                        await ws.send_json({
                            "type": "error",
                            "code": "action_failed",
                            "message": str(exc),
                            "action": action_name,
                        })
                        continue
                    finally:
                        action_db.close()

                    # Send action result back to sender
                    await ws.send_json({
                        "type": "action_result",
                        "action": action_name,
                        "status": "success",
                        "seq": result.get("entry", {}).get("seq"),
                        "result": result.get("action_result"),
                    })

                    # Broadcast canonical event frame to ALL peers in room
                    event_frame = {
                        "type": "event",
                        "seq": result.get("entry", {}).get("seq"),
                        "event_id": result.get("entry", {}).get("event_id"),
                        "event_type": result.get("entry", {}).get("event_type"),
                        "actor": {
                            "user_id": participant.user_id,
                            "display_name": participant.display_name,
                            "role": participant.encounter_role,
                            "encounter_role": participant.encounter_role,
                        },
                        "event": result.get("entry", {}).get("payload"),
                        "state": result.get("state"),
                        "created_at": result.get("entry", {}).get("created_at") or utc_now(),
                    }
                    await room.broadcast(event_frame)
                    continue

                if msg_type == "leave":
                    break

                await ws.send_json({
                    "type": "error",
                    "code": "unknown_message_type",
                    "message": f"Unsupported message type: '{msg_type}'.",
                })

        except WebSocketDisconnect:
            pass
        finally:
            room.remove_connection(ws)
            # Broadcast peer leave to remaining peers
            await room.broadcast({
                "type": "presence",
                "event": "peer_left",
                "user_id": participant.user_id,
                "display_name": participant.display_name,
                "encounter_role": participant.encounter_role,
                "roster": room.get_roster(),
            })
            if not room.participants:
                self._rooms.pop(session_id, None)


def get_catchup_events(db: sqlite3.Connection, session_id: int, from_seq: int = 0) -> list[dict[str, Any]]:
    """Return ordered event entries strictly succeeding from_seq for catch-up synchronization."""
    encounter_ledger.init_encounter_ledger_schema(db)
    rows = db.execute(
        """SELECT seq, event_id, event_type, actor_user_id, actor_role,
                  department, corrigendum_of, payload_json, prev_hash, event_hash, created_at
           FROM encounter_events
           WHERE session_id = ? AND seq > ?
           ORDER BY seq ASC""",
        (session_id, from_seq),
    ).fetchall()
    results = []
    for r in rows:
        payload = json.loads(r["payload_json"])
        results.append({
            "seq": r["seq"],
            "event_id": r["event_id"],
            "event_type": r["event_type"],
            "actor_user_id": r["actor_user_id"],
            "actor_role": r["actor_role"],
            "department": r["department"],
            "corrigendum_of": r["corrigendum_of"],
            "created_at": r["created_at"],
            "payload": payload,
            "event_hash": r["event_hash"],
        })
    return results


def get_session_snapshot(db: sqlite3.Connection, session_id: int) -> dict[str, Any]:
    """Retrieve current authoritative simulation state, patient demographics, and ledger sequence."""
    import main

    row = db.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
    if not row:
        return {}

    events = encounter_ledger.get_events(db, session_id)
    # WP-04: Fail closed — never substitute live CASES when pinned snapshot is invalid/missing
    case_def = snapshot_validator.get_validated_case_snapshot(db, row)

    scn = simulation.resolve_scenario(row["case_id"], case_def)
    if scn:
        st = simulation.replay(scn, events)
        cur = simulation.current_state(scn, st)
        sim_state = {**cur, "done_interventions": list(st.get("done", {}).keys())}
    else:
        sim_state = {"vitals": case_def.get("vitals", {}), "done_interventions": []}

    tail = db.execute(
        "SELECT MAX(seq) FROM encounter_events WHERE session_id=?", (session_id,)
    ).fetchone()
    current_seq = tail[0] if (tail and tail[0] is not None) else 0

    location = {}
    try:
        import department_transfers
        location = department_transfers.get_session_location(db, session_id)
    except Exception:
        pass

    return {
        "session_id": session_id,
        "case_id": row["case_id"],
        "mode": row["mode"],
        "status": row["status"],
        "current_seq": current_seq,
        "state": sim_state,
        "location": location,
        "patient": {
            "age": case_def.get("age"),
            "sex": case_def.get("sex"),
            "appearance": case_def.get("appearance"),
            "phenotype": case_def.get("phenotype", ""),
        },
    }


def execute_authoritative_action(
    db: sqlite3.Connection,
    *,
    session_id: int,
    participant: Participant,
    action: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """Execute a validated clinical action against the simulation engine and append to the ledger."""
    import main

    s = db.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
    if not s:
        raise ValueError(f"Session {session_id} not found.")
    exam_verdict = exam_integrity.validate_examination_state(
        db,
        session_row=s,
        actor={
            "user_id": participant.user_id,
            "role": participant.user_role,
            "institution_id": participant.institution_id,
        },
        stage="clinical_action",
        channel="websocket",
        action_name=action,
    )
    if not exam_verdict.allowed:
        db.commit()
        raise PermissionError(exam_verdict.reason)
    if s["status"] != "active":
        raise ValueError(f"Session {session_id} is no longer active.")

    # WP-04: Fail closed — never substitute live CASES when pinned snapshot is invalid/missing
    case_def = snapshot_validator.get_validated_case_snapshot(db, s)
    if not case_def:
        raise ValueError(f"Clinical case '{s['case_id']}' definition not found.")

    scn = simulation.resolve_scenario(s["case_id"], case_def)
    events = encounter_ledger.get_events(db, session_id)
    st = simulation.replay(scn, events) if scn else None

    action_result: dict[str, Any] = {}
    ledger_entry: dict[str, Any] = {}

    if action == "examine":
        action_key = str(payload.get("action") or payload.get("key") or "").strip()
        if not action_key:
            raise ValueError("Examination action key is required.")
        if not scn:
            raise ValueError("Physiological simulation is not configured for this case.")

        res = simulation.examine(scn, st, action_key)
        entry = encounter_ledger.append_event(
            db,
            session_id,
            {"type": "sim_examine", "key": action_key, "finding": res["finding"]},
            actor_user_id=participant.user_id,
            actor_role=participant.encounter_role,
        )
        action_result = {"action": action_key, "finding": res["finding"], "measured": res.get("measured", False)}
        ledger_entry = entry

    elif action == "intervene":
        action_key = str(payload.get("action") or payload.get("key") or "").strip()
        params = payload.get("params") or {}
        if not action_key:
            raise ValueError("Intervention action key is required.")
        if not scn:
            raise ValueError("Physiological simulation is not configured for this case.")

        # Triage nurse can perform bedside resuscitation/nursing interventions
        if participant.encounter_role == "triage_nurse":
            nursing_allowed = {
                "oxygen", "fluids", "monitoring", "escalate", "positioning",
                "suction", "bag_valve_mask", "measure:spo2", "measure:bp", "measure:temp"
            }
            if action_key not in nursing_allowed:
                raise ValueError(
                    f"Intervention '{action_key}' exceeds triage nursing scope of practice. Escalation to doctor required."
                )

        verdict = clinical_rules.validate_intervention(scn, case_def, action_key, done_interventions=st["done"].keys())
        if not verdict.allowed:
            encounter_ledger.append_event(
                db,
                session_id,
                verdict.as_event(action_key),
                actor_user_id=participant.user_id,
                actor_role=participant.encounter_role,
            )
            raise ValueError(verdict.message)

        res = simulation.intervene(scn, st, action_key, params=params)
        ev_payload = {"type": "sim_intervene", "key": action_key, "label": res["label"]}
        if res.get("params"):
            ev_payload["params"] = res["params"]

        entry = encounter_ledger.append_event(
            db,
            session_id,
            ev_payload,
            actor_user_id=participant.user_id,
            actor_role=participant.encounter_role,
        )
        action_result = {"action": action_key, "label": res["label"], "already": res.get("already", False)}
        ledger_entry = entry

    elif action == "prescribe":
        if participant.encounter_role != "doctor":
            raise ValueError("Only physicians / resus leads can initiate new prescriptions.")

        med_id = str(payload.get("med_id") or "").strip()
        if not med_id:
            raise ValueError("Medication ID is required.")
        dose = payload.get("dose")
        route = payload.get("route")
        frequency = str(payload.get("frequency") or "Once stat").strip()
        indication = str(payload.get("indication") or "Clinical resuscitation").strip()
        auto_administer = bool(payload.get("auto_administer", True))

        import hospital_workflows
        hospital_workflows.init_hospital_schema(db, main.CASES)
        res = hospital_workflows.create_prescription_and_administer(
            db,
            session_row=s,
            case=case_def,
            med_id=med_id,
            dose=dose,
            route=route,
            frequency=frequency,
            indication=indication,
            prescribed_by=participant.display_name,
            auto_administer=auto_administer,
        )
        # Fetch the newly appended prescription event
        tail_rows = encounter_ledger.get_catchup_events(db, session_id, from_seq=0)
        entry = tail_rows[-1] if tail_rows else {"seq": 0, "payload": res}
        action_result = res
        ledger_entry = entry

    elif action == "administer":
        rx_id = str(payload.get("prescription_id") or "").strip()
        if not rx_id:
            raise ValueError("Prescription ID is required.")

        import hospital_workflows
        hospital_workflows.init_hospital_schema(db, main.CASES)
        res = hospital_workflows.administer_prescription(
            db,
            session_row=s,
            case=case_def,
            prescription_id=rx_id,
            administered_by=participant.display_name,
        )
        tail_rows = encounter_ledger.get_catchup_events(db, session_id, from_seq=0)
        entry = tail_rows[-1] if tail_rows else {"seq": 0, "payload": res}
        action_result = res
        ledger_entry = entry

    elif action == "triage":
        category = str(payload.get("category") or "urgent").strip().lower()
        acuity = int(payload.get("acuity") or 2)
        notes = str(payload.get("notes") or "").strip()
        triage_payload = {
            "type": "triage_assessment",
            "category": category,
            "acuity": acuity,
            "notes": notes,
            "assessed_by": participant.display_name,
            "assessed_role": participant.encounter_role,
        }
        entry = encounter_ledger.append_event(
            db,
            session_id,
            triage_payload,
            actor_user_id=participant.user_id,
            actor_role=participant.encounter_role,
            department="triage",
        )
        action_result = triage_payload
        ledger_entry = entry

    elif action == "order":
        test_id = str(payload.get("test_id") or "").strip()
        indication = str(payload.get("indication") or "Diagnostic workup").strip()
        if not test_id:
            raise ValueError("Diagnostic investigation test ID is required.")

        import hospital_workflows
        hospital_workflows.init_hospital_schema(db, main.CASES)
        res = hospital_workflows.create_investigation_order(
            db,
            session_row=s,
            case=case_def,
            test_id=test_id,
            indication=indication,
            ordered_by=participant.display_name,
        )
        tail_rows = encounter_ledger.get_catchup_events(db, session_id, from_seq=0)
        entry = tail_rows[-1] if tail_rows else {"seq": 0, "payload": res}
        action_result = res
        ledger_entry = entry

    elif action == "transfer":
        if participant.encounter_role != "doctor":
            raise ValueError("Patient transfer authorization requires physician order.")

        to_dept = str(payload.get("to_department") or "").strip()
        reason = str(payload.get("reason_for_transfer") or "").strip()
        if not to_dept:
            raise ValueError("Target department is required.")
        if len(reason) < 5:
            raise ValueError("Reason for transfer must be at least 5 characters.")

        import department_transfers
        department_transfers.init_department_transfer_schema(db)
        res = department_transfers.transfer_patient(
            db,
            session_id=session_id,
            to_department=to_dept,
            reason_for_transfer=reason,
            actor_user_id=participant.user_id,
            actor_role=participant.encounter_role,
            room_id=payload.get("room_id"),
            target_bed_id=payload.get("target_bed_id"),
            handover_id=payload.get("handover_id"),
            sbar=payload.get("sbar"),
            receiving_role=str(payload.get("receiving_role") or "receiving_team"),
        )
        tail_rows = encounter_ledger.get_catchup_events(db, session_id, from_seq=0)
        entry = tail_rows[-1] if tail_rows else {"seq": 0, "payload": res}
        action_result = res
        ledger_entry = entry

    elif action == "note":
        note_type = str(payload.get("note_type") or "clinical_note").strip()
        text = str(payload.get("text") or payload.get("assessment") or "").strip()
        if not text:
            raise ValueError("Clinical note text cannot be blank.")

        note_payload = {
            "type": "clinical_note",
            "note_type": note_type,
            "text": text,
            "author": participant.display_name,
            "author_role": participant.encounter_role,
        }
        entry = encounter_ledger.append_event(
            db,
            session_id,
            note_payload,
            actor_user_id=participant.user_id,
            actor_role=participant.encounter_role,
        )
        action_result = note_payload
        ledger_entry = entry

    else:
        raise ValueError(f"Unsupported action type: '{action}'.")

    # Recompute updated simulation state after ledger append
    updated_events = encounter_ledger.get_events(db, session_id)
    if scn:
        new_st = simulation.replay(scn, updated_events)
        updated_state = {**simulation.current_state(scn, new_st), "done_interventions": list(new_st.get("done", {}).keys())}
    else:
        updated_state = {"vitals": case_def.get("vitals", {}), "done_interventions": []}

    return {
        "entry": ledger_entry,
        "action_result": action_result,
        "state": updated_state,
    }


# Singleton instance
hub = MultiplayerHub()
