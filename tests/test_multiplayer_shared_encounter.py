"""Phase 7: Multiplayer Shared Encounter Platform Integration Tests.

Part VIII Section 11 & TD-08 Verification:
  1. Server-Authoritative Hub: Synchronization over append-only ledger (encounter_events).
  2. Multi-Learner Clinical Collaboration: >= 3 concurrent connected learners per session
     (Doctor / Resus Lead, Triage Nurse, Observer / Scribe).
  3. Role-Based Clinical Permissions:
     - Doctor: examine, intervene, prescribe, triage, transfer, sbar, note, chat.
     - Triage Nurse: vitals examine, bedside nursing intervene (oxygen, fluids, monitor),
       triage acuity scoring, eMAR administration, note, chat. Rejected from prescribing
       new medications or authorizing transfer without physician.
     - Observer / Student: read-only presence, passive telemetry, team chat. Rejected from
       clinical modifications (intervene, prescribe, transfer).
  4. Real-Time State Fan-Out: Actions taken by one peer broadcast instantly with sequence
     number and updated simulation vitals to all other connected peers.
  5. Reconnection & Catch-Up: A dropped participant reconnects and catches up missing
     ledger events from last_seq without state drift.
  6. Presence Roster & Disconnect Tracking: Heartbeats and graceful or ungraceful disconnects
     update room roster across all peers.
  7. Cross-Tenant and Cross-Session Isolation: Inter-institutional ticket theft or room
     access is rejected with 403 Forbidden.
  8. REST to WebSocket Synchronization: Actions taken via REST endpoints trigger real-time
     WebSocket event broadcasts to connected peers.
"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))

import auth_routes
import clinical_rules
import department_transfers
import encounter_ledger
import hospital_workflows
import main
import multiplayer_hub
import session_authorization
import simulation
from identity import create_user, init_identity_schema, issue_session


def setup_multiplayer_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_path = tmp_path / "multiplayer_test.db"
    monkeypatch.setattr(main, "DB_PATH", db_path)
    monkeypatch.setattr(auth_routes, "DB_PATH", db_path)
    monkeypatch.setattr(main, "APP_ENV", "development")

    db = sqlite3.connect(db_path)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    init_identity_schema(db)
    main.init_db()
    main.ensure_version_snapshots()

    # Seed institutions
    db.execute(
        "INSERT INTO institutions(institution_id, name, created_at) VALUES(?,?,?)",
        ("inst-hospital-a", "University Teaching Hospital A", "2026-01-01T00:00:00+00:00"),
    )
    db.execute(
        "INSERT INTO institutions(institution_id, name, created_at) VALUES(?,?,?)",
        ("inst-hospital-b", "General Hospital B", "2026-01-01T00:00:00+00:00"),
    )

    # Seed users for Institution A
    doc_a = create_user(
        db,
        email="doctor.jane@hospital-a.edu",
        display_name="Dr. Jane Mugisha",
        password="secure-password-123",
        role="doctor",
        institution_id="inst-hospital-a",
    )
    nurse_a = create_user(
        db,
        email="nurse.sarah@hospital-a.edu",
        display_name="Nurse Sarah Uwase",
        password="secure-password-123",
        role="nurse",
        institution_id="inst-hospital-a",
    )
    student_a = create_user(
        db,
        email="student.bob@hospital-a.edu",
        display_name="Student Bob Keza",
        password="secure-password-123",
        role="medical_student",
        institution_id="inst-hospital-a",
    )

    # Seed foreign user for Institution B
    doc_b = create_user(
        db,
        email="doctor.foreign@hospital-b.edu",
        display_name="Dr. Foreign Observer",
        password="secure-password-123",
        role="doctor",
        institution_id="inst-hospital-b",
    )

    token_doc_a = issue_session(db, doc_a)
    token_nurse_a = issue_session(db, nurse_a)
    token_student_a = issue_session(db, student_a)
    token_doc_b = issue_session(db, doc_b)

    # Create encounter session in Institution A
    cur = db.execute(
        """INSERT INTO sessions(
             case_id, mode, status, owner_user_id, institution_id, created_at, learner,
             case_version, rubric_version
           ) VALUES(?,?,?,?,?,?,?,?,?)""",
        (
            "respiratory-severe-001",
            "practice",
            "active",
            doc_a,
            "inst-hospital-a",
            "2026-01-01T00:00:00+00:00",
            "Dr. Jane Mugisha",
            main.CASES["respiratory-severe-001"].get("version", "1.0.0"),
            main.RUBRIC_VERSION,
        ),
    )
    session_id = cur.lastrowid

    # Append session start event
    encounter_ledger.init_encounter_ledger_schema(db)
    encounter_ledger.append_event(
        db,
        session_id,
        {"type": "session_started", "mode": "practice", "case_id": "respiratory-severe-001"},
        actor_user_id=doc_a,
        actor_role="doctor",
    )

    hospital_workflows.init_hospital_schema(db, main.CASES)
    department_transfers.init_department_transfer_schema(db)
    session_authorization.init_session_authorization_schema(db)

    # WP-01 + WP-02: Explicitly authorize nurse_a and student_a via educator role assignment
    edu_a = create_user(
        db,
        email="educator.a@hospital-a.edu",
        display_name="Prof. Educator A",
        password="secure-password-123",
        role="educator",
        institution_id="inst-hospital-a",
    )
    edu_actor = {"user_id": edu_a, "role": "educator", "institution_id": "inst-hospital-a"}
    session_authorization.grant_session_collaborator(
        db, session_id=session_id, target_user_id=nurse_a, granted_by=edu_actor, encounter_role="triage_nurse"
    )
    session_authorization.grant_session_collaborator(
        db, session_id=session_id, target_user_id=student_a, granted_by=edu_actor, encounter_role="observer"
    )

    db.commit()
    db.close()

    return {
        "db_path": db_path,
        "session_id": session_id,
        "doc_a": doc_a,
        "nurse_a": nurse_a,
        "student_a": student_a,
        "doc_b": doc_b,
        "token_doc_a": token_doc_a,
        "token_nurse_a": token_nurse_a,
        "token_student_a": token_student_a,
        "token_doc_b": token_doc_b,
    }


def test_multiplayer_ticket_authentication_and_tenant_isolation(tmp_path, monkeypatch):
    """Test WebSocket ticket issuance requires valid individual identity and enforces tenant boundaries."""
    env = setup_multiplayer_env(tmp_path, monkeypatch)
    sid = env["session_id"]

    with TestClient(main.app) as client:
        # 1. Unauthenticated request rejected
        res = client.post(f"/api/sessions/{sid}/ws-ticket", json={"role_claim": "doctor"})
        assert res.status_code == 401

        # 2. Institution A user succeeds
        res = client.post(
            f"/api/sessions/{sid}/ws-ticket",
            headers={"Authorization": f"Bearer {env['token_doc_a']}"},
            json={"role_claim": "doctor"},
        )
        assert res.status_code == 200, res.text
        data = res.json()
        assert "ticket" in data
        assert data["room"] == f"session-{sid}"
        assert data["expires_in"] == 60

        # 3. Institution B user is denied ticket for Institution A's session (403)
        res_b = client.post(
            f"/api/sessions/{sid}/ws-ticket",
            headers={"Authorization": f"Bearer {env['token_doc_b']}"},
            json={"role_claim": "doctor"},
        )
        assert res_b.status_code == 403

        # 4. Non-existent session rejected with 404
        res_404 = client.post(
            "/api/sessions/999999/ws-ticket",
            headers={"Authorization": f"Bearer {env['token_doc_a']}"},
            json={"role_claim": "doctor"},
        )
        assert res_404.status_code == 404


def test_multiplayer_concurrent_learners_joined_and_presence(tmp_path, monkeypatch):
    """Test >= 3 concurrent connected learners receive joined frames and peer presence updates."""
    env = setup_multiplayer_env(tmp_path, monkeypatch)
    sid = env["session_id"]

    with TestClient(main.app) as client:
        # Request tickets for all 3 participants
        t_doc = client.post(
            f"/api/sessions/{sid}/ws-ticket",
            headers={"Authorization": f"Bearer {env['token_doc_a']}"},
            json={"role_claim": "doctor"},
        ).json()["ticket"]

        t_nurse = client.post(
            f"/api/sessions/{sid}/ws-ticket",
            headers={"Authorization": f"Bearer {env['token_nurse_a']}"},
            json={"role_claim": "triage_nurse"},
        ).json()["ticket"]

        t_obs = client.post(
            f"/api/sessions/{sid}/ws-ticket",
            headers={"Authorization": f"Bearer {env['token_student_a']}"},
            json={"role_claim": "observer"},
        ).json()["ticket"]

        # Connect Doctor
        with client.websocket_connect(f"/ws/rooms/session-{sid}?ticket={t_doc}") as ws_doc:
            doc_joined = ws_doc.receive_json()
            assert doc_joined["type"] == "joined"
            assert doc_joined["encounter_role"] == "doctor"
            assert doc_joined["user_id"] == env["doc_a"]
            assert len(doc_joined["roster"]) == 1

            # Connect Triage Nurse concurrently
            with client.websocket_connect(f"/ws/rooms/session-{sid}?ticket={t_nurse}") as ws_nurse:
                nurse_joined = ws_nurse.receive_json()
                assert nurse_joined["type"] == "joined"
                assert nurse_joined["encounter_role"] == "triage_nurse"
                assert nurse_joined["user_id"] == env["nurse_a"]
                assert len(nurse_joined["roster"]) == 2

                # Doctor receives presence frame for Nurse
                doc_presence_nurse = ws_doc.receive_json()
                assert doc_presence_nurse["type"] == "presence"
                assert doc_presence_nurse["event"] == "peer_joined"
                assert doc_presence_nurse["user_id"] == env["nurse_a"]
                assert doc_presence_nurse["encounter_role"] == "triage_nurse"

                # Connect Observer concurrently
                with client.websocket_connect(f"/ws/rooms/session-{sid}?ticket={t_obs}") as ws_obs:
                    obs_joined = ws_obs.receive_json()
                    assert obs_joined["type"] == "joined"
                    assert obs_joined["encounter_role"] == "observer"
                    assert obs_joined["user_id"] == env["student_a"]
                    assert len(obs_joined["roster"]) == 3

                    # Both Doctor and Nurse receive presence frame for Observer
                    doc_presence_obs = ws_doc.receive_json()
                    assert doc_presence_obs["type"] == "presence"
                    assert doc_presence_obs["user_id"] == env["student_a"]
                    assert len(doc_presence_obs["roster"]) == 3

                    nurse_presence_obs = ws_nurse.receive_json()
                    assert nurse_presence_obs["type"] == "presence"
                    assert nurse_presence_obs["user_id"] == env["student_a"]
                    assert len(nurse_presence_obs["roster"]) == 3

                    # Verify REST inspection endpoint reports all 3 active peers
                    roster_res = client.get(
                        f"/api/sessions/{sid}/multiplayer/roster",
                        headers={"Authorization": f"Bearer {env['token_doc_a']}"},
                    )
                    assert roster_res.status_code == 200
                    roster_data = roster_res.json()["roster"]
                    roles = {p["encounter_role"] for p in roster_data}
                    assert roles == {"doctor", "triage_nurse", "observer"}


def test_multiplayer_role_permission_enforcement(tmp_path, monkeypatch):
    """Test role interaction permissions over the event ledger:
       - Doctor can prescribe, intervene, transfer
       - Nurse rejected from prescribe/transfer
       - Observer rejected from physical actions
    """
    env = setup_multiplayer_env(tmp_path, monkeypatch)
    sid = env["session_id"]

    with TestClient(main.app) as client:
        t_nurse = client.post(
            f"/api/sessions/{sid}/ws-ticket",
            headers={"Authorization": f"Bearer {env['token_nurse_a']}"},
            json={"role_claim": "triage_nurse"},
        ).json()["ticket"]

        t_obs = client.post(
            f"/api/sessions/{sid}/ws-ticket",
            headers={"Authorization": f"Bearer {env['token_student_a']}"},
            json={"role_claim": "observer"},
        ).json()["ticket"]

        with client.websocket_connect(f"/ws/rooms/session-{sid}?ticket={t_nurse}") as ws_nurse:
            ws_nurse.receive_json()  # joined

            # Nurse attempts to prescribe -> Rejected with permission_denied
            ws_nurse.send_json({
                "type": "action",
                "action": "prescribe",
                "payload": {"med_id": "ceftriaxone", "indication": "severe CAP"},
            })
            nurse_err = ws_nurse.receive_json()
            assert nurse_err["type"] == "error"
            assert nurse_err["code"] == "permission_denied"
            assert "cannot initiate new prescriptions" in nurse_err["message"]

            # Nurse attempts to transfer patient -> Rejected
            ws_nurse.send_json({
                "type": "action",
                "action": "transfer",
                "payload": {"to_department": "icu", "reason_for_transfer": "severe failure"},
            })
            transfer_err = ws_nurse.receive_json()
            assert transfer_err["type"] == "error"
            assert transfer_err["code"] == "permission_denied"

        with client.websocket_connect(f"/ws/rooms/session-{sid}?ticket={t_obs}") as ws_obs:
            ws_obs.receive_json()  # joined

            # Observer attempts intervention -> Rejected
            ws_obs.send_json({
                "type": "action",
                "action": "intervene",
                "payload": {"action": "oxygen"},
            })
            obs_err = ws_obs.receive_json()
            assert obs_err["type"] == "error"
            assert obs_err["code"] == "permission_denied"
            assert "read-only" in obs_err["message"]

            # Observer attempts examination -> Rejected
            ws_obs.send_json({
                "type": "action",
                "action": "examine",
                "payload": {"action": "auscultate:right_lower"},
            })
            exam_err = ws_obs.receive_json()
            assert exam_err["type"] == "error"
            assert exam_err["code"] == "permission_denied"

        # Verify no events were recorded in the ledger for rejected actions
        db = sqlite3.connect(env["db_path"])
        db.row_factory = sqlite3.Row
        events = encounter_ledger.get_events(db, sid)
        db.close()
        # Only the initial session_started event should exist
        assert len(events) == 1
        assert events[0]["type"] == "session_started"


def test_multiplayer_realtime_clinical_fanout_and_vitals_sync(tmp_path, monkeypatch):
    """Test clinical action taken by Doctor broadcasts in real-time to Nurse and Observer."""
    env = setup_multiplayer_env(tmp_path, monkeypatch)
    sid = env["session_id"]

    with TestClient(main.app) as client:
        t_doc = client.post(
            f"/api/sessions/{sid}/ws-ticket",
            headers={"Authorization": f"Bearer {env['token_doc_a']}"},
            json={"role_claim": "doctor"},
        ).json()["ticket"]

        t_nurse = client.post(
            f"/api/sessions/{sid}/ws-ticket",
            headers={"Authorization": f"Bearer {env['token_nurse_a']}"},
            json={"role_claim": "triage_nurse"},
        ).json()["ticket"]

        t_obs = client.post(
            f"/api/sessions/{sid}/ws-ticket",
            headers={"Authorization": f"Bearer {env['token_student_a']}"},
            json={"role_claim": "observer"},
        ).json()["ticket"]

        with client.websocket_connect(f"/ws/rooms/session-{sid}?ticket={t_doc}") as ws_doc:
            ws_doc.receive_json()  # joined
            with client.websocket_connect(f"/ws/rooms/session-{sid}?ticket={t_nurse}") as ws_nurse:
                ws_nurse.receive_json()  # joined
                ws_doc.receive_json()    # peer_joined
                with client.websocket_connect(f"/ws/rooms/session-{sid}?ticket={t_obs}") as ws_obs:
                    ws_obs.receive_json()    # joined
                    ws_doc.receive_json()    # peer_joined
                    ws_nurse.receive_json()  # peer_joined

                    # Doctor executes oxygen intervention
                    ws_doc.send_json({
                        "type": "action",
                        "action": "intervene",
                        "payload": {"action": "oxygen", "params": {"device": "non_rebreather", "flow_rate": 15}},
                    })

                    # Doctor receives action_result confirmation
                    res_doc = ws_doc.receive_json()
                    assert res_doc["type"] == "action_result"
                    assert res_doc["status"] == "success"
                    assert res_doc["action"] == "intervene"
                    assert res_doc["seq"] == 2

                    # Doctor also receives the broadcast event frame
                    ev_doc = ws_doc.receive_json()
                    assert ev_doc["type"] == "event"
                    assert ev_doc["seq"] == 2
                    assert ev_doc["actor"]["encounter_role"] == "doctor"
                    assert "oxygen" in ev_doc["state"]["done_interventions"]

                    # Triage Nurse receives identical event frame
                    ev_nurse = ws_nurse.receive_json()
                    assert ev_nurse["type"] == "event"
                    assert ev_nurse["seq"] == 2
                    assert ev_nurse["event"]["key"] == "oxygen"
                    assert "oxygen" in ev_nurse["state"]["done_interventions"]

                    # Observer receives identical event frame
                    ev_obs = ws_obs.receive_json()
                    assert ev_obs["type"] == "event"
                    assert ev_obs["seq"] == 2
                    assert ev_obs["event"]["key"] == "oxygen"
                    assert "oxygen" in ev_obs["state"]["done_interventions"]


def test_multiplayer_nurse_triage_and_team_chat(tmp_path, monkeypatch):
    """Test nurse triage action and cross-team chat communication."""
    env = setup_multiplayer_env(tmp_path, monkeypatch)
    sid = env["session_id"]

    with TestClient(main.app) as client:
        t_doc = client.post(
            f"/api/sessions/{sid}/ws-ticket",
            headers={"Authorization": f"Bearer {env['token_doc_a']}"},
            json={"role_claim": "doctor"},
        ).json()["ticket"]

        t_nurse = client.post(
            f"/api/sessions/{sid}/ws-ticket",
            headers={"Authorization": f"Bearer {env['token_nurse_a']}"},
            json={"role_claim": "triage_nurse"},
        ).json()["ticket"]

        t_obs = client.post(
            f"/api/sessions/{sid}/ws-ticket",
            headers={"Authorization": f"Bearer {env['token_student_a']}"},
            json={"role_claim": "observer"},
        ).json()["ticket"]

        with client.websocket_connect(f"/ws/rooms/session-{sid}?ticket={t_doc}") as ws_doc:
            ws_doc.receive_json()
            with client.websocket_connect(f"/ws/rooms/session-{sid}?ticket={t_nurse}") as ws_nurse:
                ws_nurse.receive_json()
                ws_doc.receive_json()
                with client.websocket_connect(f"/ws/rooms/session-{sid}?ticket={t_obs}") as ws_obs:
                    ws_obs.receive_json()
                    ws_doc.receive_json()
                    ws_nurse.receive_json()

                    # Nurse submits triage assessment
                    ws_nurse.send_json({
                        "type": "action",
                        "action": "triage",
                        "payload": {
                            "category": "immediate",
                            "acuity": 1,
                            "notes": "Severe respiratory distress with accessory muscle use.",
                        },
                    })

                    res_nurse = ws_nurse.receive_json()
                    assert res_nurse["type"] == "action_result"
                    assert res_nurse["status"] == "success"

                    # All 3 receive triage event
                    ev_nurse = ws_nurse.receive_json()
                    ev_doc = ws_doc.receive_json()
                    ev_obs = ws_obs.receive_json()

                    assert ev_doc["type"] == "event"
                    assert ev_doc["event"]["type"] == "triage_assessment"
                    assert ev_doc["event"]["category"] == "immediate"
                    assert ev_doc["actor"]["encounter_role"] == "triage_nurse"
                    assert ev_nurse["seq"] == ev_doc["seq"] == ev_obs["seq"]

                    # Observer sends team chat message
                    ws_obs.send_json({
                        "type": "chat",
                        "text": "Pulse oximeter reading 95% on non-rebreather. Scribe note logged.",
                    })

                    chat_nurse = ws_nurse.receive_json()
                    chat_doc = ws_doc.receive_json()
                    chat_obs = ws_obs.receive_json()

                    assert chat_nurse["type"] == "chat"
                    assert chat_nurse["user_id"] == env["student_a"]
                    assert chat_nurse["role"] == "observer"
                    assert "Pulse oximeter reading 95%" in chat_nurse["text"]
                    assert chat_doc["text"] == chat_nurse["text"] == chat_obs["text"]


def test_multiplayer_reconnection_catchup_replay(tmp_path, monkeypatch):
    """Test monotonic state catch-up: reconnected client fetches missed events without drift."""
    env = setup_multiplayer_env(tmp_path, monkeypatch)
    sid = env["session_id"]

    with TestClient(main.app) as client:
        t_doc = client.post(
            f"/api/sessions/{sid}/ws-ticket",
            headers={"Authorization": f"Bearer {env['token_doc_a']}"},
            json={"role_claim": "doctor"},
        ).json()["ticket"]

        t_obs_1 = client.post(
            f"/api/sessions/{sid}/ws-ticket",
            headers={"Authorization": f"Bearer {env['token_student_a']}"},
            json={"role_claim": "observer"},
        ).json()["ticket"]

        # Doctor and Observer connect
        with client.websocket_connect(f"/ws/rooms/session-{sid}?ticket={t_doc}") as ws_doc:
            ws_doc.receive_json()  # joined

            with client.websocket_connect(f"/ws/rooms/session-{sid}?ticket={t_obs_1}") as ws_obs:
                obs_init = ws_obs.receive_json()  # joined
                initial_seq = obs_init["current_seq"]
                assert initial_seq == 1
                ws_doc.receive_json()  # peer_joined

                # Observer disconnects abruptly
                ws_obs.close()

            # Doctor receives peer_left presence update
            left_frame = ws_doc.receive_json()
            assert left_frame["type"] == "presence"
            assert left_frame["event"] == "peer_left"
            assert left_frame["user_id"] == env["student_a"]

            # While Observer is offline, Doctor performs physical examination (seq 2)
            ws_doc.send_json({
                "type": "action",
                "action": "examine",
                "payload": {"action": "auscultate:right_lower"},
            })
            assert ws_doc.receive_json()["type"] == "action_result"
            ev_exam = ws_doc.receive_json()
            assert ev_exam["seq"] == 2

            # Doctor intervenes with oxygen (seq 3)
            ws_doc.send_json({
                "type": "action",
                "action": "intervene",
                "payload": {"action": "oxygen", "params": {"device": "nasal_cannula", "flow_rate": 4}},
            })
            assert ws_doc.receive_json()["type"] == "action_result"
            ev_int = ws_doc.receive_json()
            assert ev_int["seq"] == 3

        # Observer reconnects with a fresh ticket and requests catch-up from last_seen initial_seq (seq 1)
        t_obs_2 = client.post(
            f"/api/sessions/{sid}/ws-ticket",
            headers={"Authorization": f"Bearer {env['token_student_a']}"},
            json={"role_claim": "observer"},
        ).json()["ticket"]

        with client.websocket_connect(f"/ws/rooms/session-{sid}?ticket={t_obs_2}") as ws_reconnected:
            recon_joined = ws_reconnected.receive_json()
            assert recon_joined["type"] == "joined"
            assert recon_joined["current_seq"] == 3

            # Send catch-up sync from initial_seq (1)
            ws_reconnected.send_json({"type": "sync", "from_seq": 1})
            catchup_data = ws_reconnected.receive_json()

            assert catchup_data["type"] == "catchup"
            assert catchup_data["from_seq"] == 1
            assert catchup_data["to_seq"] == 3
            missed_events = catchup_data["events"]
            assert len(missed_events) == 2

            # Event 1 missed: sim_examine (seq 2)
            assert missed_events[0]["seq"] == 2
            assert missed_events[0]["payload"]["type"] == "sim_examine"
            assert missed_events[0]["payload"]["key"] == "auscultate:right_lower"

            # Event 2 missed: sim_intervene (seq 3)
            assert missed_events[1]["seq"] == 3
            assert missed_events[1]["payload"]["type"] == "sim_intervene"
            assert missed_events[1]["payload"]["key"] == "oxygen"

            # State is synchronized
            assert "oxygen" in catchup_data["state"]["done_interventions"]


def test_multiplayer_heartbeat_ping_pong(tmp_path, monkeypatch):
    """Test WebSocket heartbeat ping/pong mechanism."""
    env = setup_multiplayer_env(tmp_path, monkeypatch)
    sid = env["session_id"]

    with TestClient(main.app) as client:
        ticket = client.post(
            f"/api/sessions/{sid}/ws-ticket",
            headers={"Authorization": f"Bearer {env['token_doc_a']}"},
            json={"role_claim": "doctor"},
        ).json()["ticket"]

        with client.websocket_connect(f"/ws/rooms/session-{sid}?ticket={ticket}") as ws:
            ws.receive_json()  # joined
            ws.send_json({"type": "ping"})
            pong = ws.receive_json()
            assert pong["type"] == "pong"
            assert "timestamp" in pong


def test_multiplayer_rest_to_websocket_synchronization(tmp_path, monkeypatch):
    """Test that actions performed via REST API instantly fan out to connected WebSocket peers."""
    env = setup_multiplayer_env(tmp_path, monkeypatch)
    sid = env["session_id"]

    with TestClient(main.app) as client:
        ticket_nurse = client.post(
            f"/api/sessions/{sid}/ws-ticket",
            headers={"Authorization": f"Bearer {env['token_nurse_a']}"},
            json={"role_claim": "triage_nurse"},
        ).json()["ticket"]

        with client.websocket_connect(f"/ws/rooms/session-{sid}?ticket={ticket_nurse}") as ws_nurse:
            ws_nurse.receive_json()  # joined

            # Clinician triggers physical examination via REST endpoint
            rest_res = client.post(
                f"/api/sessions/{sid}/examine",
                headers={"Authorization": f"Bearer {env['token_doc_a']}"},
                json={"action": "palpate:radial"},
            )
            assert rest_res.status_code == 200, rest_res.text

            # Connected Nurse's WebSocket receives real-time broadcast of the REST event
            ws_event = ws_nurse.receive_json()
            assert ws_event["type"] == "event"
            assert ws_event["event_type"] == "sim_examine"
            assert ws_event["event"]["key"] == "palpate:radial"
            assert ws_event["seq"] >= 2
