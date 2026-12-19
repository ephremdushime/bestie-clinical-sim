"""WP-01 Regression Tests — Centralized WebSocket & REST Session Authorization (Issue #52).

Verifies every mandatory WP-01 test scenario and acceptance criterion:
  1. Same institution, different owner (Student A vs Student B private practice session).
  2. Controlled examination isolation (same-institution peer cannot join or be added as collaborator).
  3. Different institution cross-tenant denial across REST and WebSocket.
  4. Unauthenticated ticket issuance and WebSocket connection rejection.
  5. Revoked user account, revoked auth session, and revoked collaborator grant fail closed immediately.
  6. Expired exam session and inactive/completed session rejected consistently across REST and WebSocket.
  7. Explicitly authorized collaborator works on practice sessions.
  8. Unauthorized prior event-history access denied on both WebSocket catch-up and REST ledger/replay.
"""
from __future__ import annotations

import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))

import auth_routes
import encounter_ledger
import main
import session_authorization
from identity import create_user, init_identity_schema, issue_session, revoke_session


def _setup_wp01(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_path = tmp_path / "wp01_auth.db"
    monkeypatch.setattr(main, "DB_PATH", db_path)
    monkeypatch.setattr(auth_routes, "DB_PATH", db_path)
    monkeypatch.setattr(main, "APP_ENV", "development")

    main.init_db()
    db = sqlite3.connect(db_path)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    init_identity_schema(db)

    now = "2026-01-01T00:00:00+00:00"
    db.execute("INSERT INTO institutions(institution_id, name, created_at) VALUES(?,?,?)", ("inst-a", "Hospital A", now))
    db.execute("INSERT INTO institutions(institution_id, name, created_at) VALUES(?,?,?)", ("inst-b", "Hospital B", now))

    stu_a1 = create_user(db, email="stu1@a.edu", display_name="Student A1", password="long-secure-password-1", role="medical_student", institution_id="inst-a")
    stu_a2 = create_user(db, email="stu2@a.edu", display_name="Student A2", password="long-secure-password-1", role="medical_student", institution_id="inst-a")
    edu_a = create_user(db, email="edu@a.edu", display_name="Educator A", password="long-secure-password-1", role="educator", institution_id="inst-a")
    stu_b1 = create_user(db, email="stu1@b.edu", display_name="Student B1", password="long-secure-password-1", role="medical_student", institution_id="inst-b")

    tok = {
        "stu_a1": issue_session(db, stu_a1),
        "stu_a2": issue_session(db, stu_a2),
        "edu_a": issue_session(db, edu_a),
        "stu_b1": issue_session(db, stu_b1),
    }
    db.commit()
    db.close()

    return {
        "db_path": db_path,
        "uids": {"stu_a1": stu_a1, "stu_a2": stu_a2, "edu_a": edu_a, "stu_b1": stu_b1},
        "hdr": {k: {"Authorization": f"Bearer {v}"} for k, v in tok.items()},
        "tok": tok,
    }


def _start_practice_session(client: TestClient, headers: dict[str, str]) -> int:
    res = client.post("/api/sessions", headers=headers, json={"case_id": "respiratory-severe-001", "mode": "practice"})
    assert res.status_code == 200, res.text
    return int(res.json()["session_id"])


def test_same_institution_different_owner_denied_rest_and_ws(tmp_path, monkeypatch):
    env = _setup_wp01(tmp_path, monkeypatch)
    with TestClient(main.app) as client:
        sid = _start_practice_session(client, env["hdr"]["stu_a1"])

        # Same-institution Student A2 cannot view state via REST, nor get a WS ticket via either endpoint
        assert client.get(f"/api/sessions/{sid}/state", headers=env["hdr"]["stu_a2"]).status_code == 403
        assert client.get(f"/api/sessions/{sid}/multiplayer/roster", headers=env["hdr"]["stu_a2"]).status_code == 403
        assert client.post(f"/api/sessions/{sid}/ws-ticket", headers=env["hdr"]["stu_a2"], json={}).status_code == 403
        assert client.post("/api/ws/tickets", headers=env["hdr"]["stu_a2"], json={"room": f"session-{sid}"}).status_code == 403

        # Session owner succeeds on both REST and WS
        assert client.get(f"/api/sessions/{sid}/state", headers=env["hdr"]["stu_a1"]).status_code == 200
        t_res = client.post(f"/api/sessions/{sid}/ws-ticket", headers=env["hdr"]["stu_a1"], json={})
        assert t_res.status_code == 200, t_res.text
        with client.websocket_connect(f"/ws/session/{sid}?ticket={t_res.json()['ticket']}") as ws:
            joined = ws.receive_json()
            assert joined["type"] == "joined"
            assert joined["user_id"] == env["uids"]["stu_a1"]


def test_same_institution_student_cannot_join_controlled_examination(tmp_path, monkeypatch):
    env = _setup_wp01(tmp_path, monkeypatch)
    with TestClient(main.app) as client:
        exam_res = client.post(
            "/api/educator/exams",
            headers=env["hdr"]["edu_a"],
            json={"title": "OSCE Timed Exam", "case_id": "malaria-001", "duration": 20, "pass_mark": 70},
        )
        assert exam_res.status_code == 200, exam_res.text
        exam_code = exam_res.json()["code"]

        start = client.post(
            "/api/sessions",
            headers=env["hdr"]["stu_a1"],
            json={"case_id": "malaria-001", "mode": "exam", "exam_code": exam_code},
        )
        assert start.status_code == 200, start.text
        exam_sid = int(start.json()["session_id"])

        # Another same-institution student cannot access exam via REST or WebSocket
        assert client.get(f"/api/sessions/{exam_sid}/state", headers=env["hdr"]["stu_a2"]).status_code == 403
        assert client.post(f"/api/sessions/{exam_sid}/ws-ticket", headers=env["hdr"]["stu_a2"], json={}).status_code == 403

        # Even owner or educator cannot add peer collaborators to a controlled examination
        assert client.post(
            f"/api/sessions/{exam_sid}/collaborators",
            headers=env["hdr"]["stu_a1"],
            json={"user_id": env["uids"]["stu_a2"]},
        ).status_code == 403
        assert client.post(
            f"/api/sessions/{exam_sid}/collaborators",
            headers=env["hdr"]["edu_a"],
            json={"user_id": env["uids"]["stu_a2"]},
        ).status_code == 403


def test_different_institution_and_unauthenticated_denied(tmp_path, monkeypatch):
    env = _setup_wp01(tmp_path, monkeypatch)
    with TestClient(main.app) as client:
        sid = _start_practice_session(client, env["hdr"]["stu_a1"])

        # Unauthenticated requests rejected
        assert client.post(f"/api/sessions/{sid}/ws-ticket", json={}).status_code == 401
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(f"/ws/session/{sid}"):
                pass
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(f"/ws/session/{sid}?ticket=forged-ticket"):
                pass

        # Different institution rejected on REST, WS ticket, and collaborator grant
        assert client.get(f"/api/sessions/{sid}/state", headers=env["hdr"]["stu_b1"]).status_code == 403
        assert client.post(f"/api/sessions/{sid}/ws-ticket", headers=env["hdr"]["stu_b1"], json={}).status_code == 403
        assert client.post(
            f"/api/sessions/{sid}/collaborators",
            headers=env["hdr"]["stu_a1"],
            json={"user_id": env["uids"]["stu_b1"]},
        ).status_code == 403


def test_revoked_user_and_revoked_collaborator_blocked_immediately(tmp_path, monkeypatch):
    env = _setup_wp01(tmp_path, monkeypatch)
    with TestClient(main.app) as client:
        sid = _start_practice_session(client, env["hdr"]["stu_a1"])

        # Explicitly authorize Student A2 as collaborator
        grant = client.post(
            f"/api/sessions/{sid}/collaborators",
            headers=env["hdr"]["stu_a1"],
            json={"user_id": env["uids"]["stu_a2"], "encounter_role": "observer"},
        )
        assert grant.status_code == 200, grant.text

        # Student A2 obtains ticket and connects cleanly
        t_res = client.post(f"/api/sessions/{sid}/ws-ticket", headers=env["hdr"]["stu_a2"], json={"role_claim": "observer"})
        assert t_res.status_code == 200, t_res.text

        with client.websocket_connect(f"/ws/session/{sid}?ticket={t_res.json()['ticket']}") as ws_collab:
            assert ws_collab.receive_json()["type"] == "joined"

            # Owner revokes collaborator permission while socket is open -> immediate server disconnect push
            rev = client.delete(
                f"/api/sessions/{sid}/collaborators/{env['uids']['stu_a2']}",
                headers=env["hdr"]["stu_a1"],
            )
            assert rev.status_code == 200 and rev.json()["revoked"] is True

            err = ws_collab.receive_json()
            assert err["type"] == "error"
            assert err["code"] in {"authorization_revoked", "collaboration_not_authorized"}
            with pytest.raises(WebSocketDisconnect):
                ws_collab.receive_json()

        # REST and new WS tickets are immediately denied after revocation
        assert client.get(f"/api/sessions/{sid}/state", headers=env["hdr"]["stu_a2"]).status_code == 403
        assert client.post(f"/api/sessions/{sid}/ws-ticket", headers=env["hdr"]["stu_a2"], json={}).status_code == 403

        # Also verify out-of-band auth session revocation terminates an open WebSocket on next frame
        t_owner_live = client.post(f"/api/sessions/{sid}/ws-ticket", headers=env["hdr"]["stu_a1"], json={}).json()["ticket"]
        t_owner_unused = client.post(f"/api/sessions/{sid}/ws-ticket", headers=env["hdr"]["stu_a1"], json={}).json()["ticket"]
        with client.websocket_connect(f"/ws/session/{sid}?ticket={t_owner_live}") as ws_owner:
            assert ws_owner.receive_json()["type"] == "joined"
            with sqlite3.connect(env["db_path"]) as db:
                db.row_factory = sqlite3.Row
                assert revoke_session(db, env["tok"]["stu_a1"])
                db.commit()
            ws_owner.send_json({"type": "ping"})
            revoked_frame = ws_owner.receive_json()
            assert revoked_frame["type"] == "error"
            assert revoked_frame["code"] == "auth_session_revoked"
        # Unused ticket for revoked auth session also fails closed at handshake
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(f"/ws/session/{sid}?ticket={t_owner_unused}"):
                pass


def test_expired_and_completed_sessions_rejected_on_ws(tmp_path, monkeypatch):
    env = _setup_wp01(tmp_path, monkeypatch)
    with TestClient(main.app) as client:
        # 1. Completed practice session cannot obtain WS ticket
        sid = _start_practice_session(client, env["hdr"]["stu_a1"])
        fin = client.post(f"/api/sessions/{sid}/finish", headers=env["hdr"]["stu_a1"], json={})
        assert fin.status_code == 200
        assert client.post(f"/api/sessions/{sid}/ws-ticket", headers=env["hdr"]["stu_a1"], json={}).status_code == 409

        # 2. Expired exam session rejected on both WS ticket and existing ticket handshake
        exam_res = client.post(
            "/api/educator/exams",
            headers=env["hdr"]["edu_a"],
            json={"title": "Timed Expiry Check", "case_id": "malaria-001", "duration": 5, "pass_mark": 70},
        )
        exam_code = exam_res.json()["code"]
        start = client.post(
            "/api/sessions",
            headers=env["hdr"]["stu_a1"],
            json={"case_id": "malaria-001", "mode": "exam", "exam_code": exam_code},
        )
        exam_sid = int(start.json()["session_id"])
        pre_ticket = client.post(f"/api/sessions/{exam_sid}/ws-ticket", headers=env["hdr"]["stu_a1"], json={}).json()["ticket"]

        # Backdate session start beyond 5-minute duration on authoritative server DB
        expired_start = (datetime.now(timezone.utc) - timedelta(minutes=12)).isoformat(timespec="seconds")
        with sqlite3.connect(env["db_path"]) as db:
            db.execute("UPDATE sessions SET created_at=? WHERE id=?", (expired_start, exam_sid))
            db.commit()

        assert client.post(f"/api/sessions/{exam_sid}/ws-ticket", headers=env["hdr"]["stu_a1"], json={}).status_code == 409
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(f"/ws/session/{exam_sid}?ticket={pre_ticket}"):
                pass


def test_authorized_collaborator_and_event_history_restriction(tmp_path, monkeypatch):
    env = _setup_wp01(tmp_path, monkeypatch)
    with TestClient(main.app) as client:
        sid = _start_practice_session(client, env["hdr"]["stu_a1"])

        # Owner records pre-collaboration clinical actions (seq 2 and 3)
        assert client.post(f"/api/sessions/{sid}/examine", headers=env["hdr"]["stu_a1"], json={"action": "inspect:general"}).status_code == 200
        assert client.post(f"/api/sessions/{sid}/examine", headers=env["hdr"]["stu_a1"], json={"action": "palpate:radial"}).status_code == 200

        # Owner adds Student A2 as collaborator WITHOUT prior history access (default allow_history_access=False)
        grant = client.post(
            f"/api/sessions/{sid}/collaborators",
            headers=env["hdr"]["stu_a1"],
            json={"user_id": env["uids"]["stu_a2"], "encounter_role": "observer"},
        )
        assert grant.status_code == 200, grant.text
        joined_from_seq = grant.json()["collaborator"]["joined_from_seq"]
        assert joined_from_seq >= 2
        assert grant.json()["collaborator"]["allow_history_access"] is False

        # REST full-history endpoints refuse unauthorized prior history dump
        assert client.get(f"/api/sessions/{sid}/events", headers=env["hdr"]["stu_a2"]).status_code == 403
        assert client.get(f"/api/sessions/{sid}/replay", headers=env["hdr"]["stu_a2"]).status_code == 403

        # WebSocket join succeeds but requesting pre-join catch-up (from_seq=0) is rejected
        ticket = client.post(f"/api/sessions/{sid}/ws-ticket", headers=env["hdr"]["stu_a2"], json={"role_claim": "observer"}).json()["ticket"]
        with client.websocket_connect(f"/ws/session/{sid}?ticket={ticket}") as ws:
            joined = ws.receive_json()
            assert joined["type"] == "joined"
            assert joined["allow_history_access"] is False
            assert joined["min_allowed_seq"] == joined_from_seq

            ws.send_json({"type": "sync", "from_seq": 0})
            denied = ws.receive_json()
            assert denied["type"] == "error"
            assert denied["code"] == "history_access_denied"
            assert denied["min_allowed_seq"] == joined_from_seq

            # Owner performs a NEW action AFTER collaboration began -> collaborator CAN catch up from joined_from_seq
            assert client.post(f"/api/sessions/{sid}/examine", headers=env["hdr"]["stu_a1"], json={"action": "auscultate:right_lower"}).status_code == 200
            live_ev = ws.receive_json()
            assert live_ev["type"] == "event"

            ws.send_json({"type": "sync", "from_seq": joined_from_seq})
            catchup = ws.receive_json()
            assert catchup["type"] == "catchup"
            assert all(ev["seq"] > joined_from_seq for ev in catchup["events"])
            assert len(catchup["events"]) == 1
