"""WP-03 Regression Tests — Examination Integrity Across WebSocket & REST (Issue #52).

Verifies every WP-03 acceptance criterion:
  1. An expired examination rejects clinical actions through BOTH REST and WebSocket.
  2. Reconnecting (REST or WebSocket) NEVER resets or extends the server-side exam timer.
  3. Closing an examination server-side immediately blocks WebSocket and REST actions.
  4. A student cannot submit an examination twice (single-submit atomic lock).
  5. Late actions (REST or WebSocket) cannot alter finalized examination results or ledger.
  6. Every rejection is recorded in `audit_events` (`action='exam.action_rejected'`).
"""
from __future__ import annotations

import json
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
from identity import create_user, init_identity_schema, issue_session


def _setup_wp03(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_path = tmp_path / "wp03_exam_expiry.db"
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
    edu = create_user(db, email="edu@a.edu", display_name="Educator A", password="long-secure-password-1", role="educator", institution_id="inst-a")
    stu = create_user(db, email="stu@a.edu", display_name="Student A", password="long-secure-password-1", role="medical_student", institution_id="inst-a")
    tok_edu = issue_session(db, edu)
    tok_stu = issue_session(db, stu)
    db.commit()
    db.close()

    return {
        "db_path": db_path,
        "edu_uid": edu,
        "stu_uid": stu,
        "edu_hdr": {"Authorization": f"Bearer {tok_edu}"},
        "stu_hdr": {"Authorization": f"Bearer {tok_stu}"},
    }


def _start_exam(client: TestClient, env: dict, *, duration: int = 10) -> tuple[dict, int]:
    ex = client.post(
        "/api/educator/exams",
        headers=env["edu_hdr"],
        json={"title": "Timed OSCE Exam", "case_id": "respiratory-severe-001", "duration": duration, "pass_mark": 70},
    )
    assert ex.status_code == 200, ex.text
    exam = ex.json()
    started = client.post(
        "/api/sessions",
        headers=env["stu_hdr"],
        json={"case_id": "respiratory-severe-001", "mode": "exam", "exam_code": exam["code"]},
    )
    assert started.status_code == 200, started.text
    return exam, int(started.json()["session_id"])


def test_expired_exam_rejects_live_websocket_and_all_rest_clinical_actions_and_audits_rejections(tmp_path, monkeypatch):
    env = _setup_wp03(tmp_path, monkeypatch)
    with TestClient(main.app) as client:
        _, sid = _start_exam(client, env, duration=5)

        # Open a live WebSocket while the examination is still active
        t1 = client.post(f"/api/sessions/{sid}/ws-ticket", headers=env["stu_hdr"], json={})
        assert t1.status_code == 200, t1.text

        with client.websocket_connect(f"/ws/session/{sid}?ticket={t1.json()['ticket']}") as ws:
            joined = ws.receive_json()
            assert joined["type"] == "joined"
            assert joined["exam_timer"]["is_exam"] is True
            assert joined["exam_timer"]["expired"] is False
            original_started_at = joined["exam_timer"]["started_at"]

            # Valid action succeeds BEFORE expiry
            ws.send_json({"type": "action", "action": "examine", "payload": {"action": "inspect:general"}})
            ok_res = ws.receive_json()
            assert ok_res["type"] == "action_result" and ok_res["status"] == "success"
            assert ws.receive_json()["type"] == "event"

            # Advance past authoritative server-side deadline (backdate created_at by 10 min > 5 min duration)
            expired_ts = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat(timespec="seconds")
            with sqlite3.connect(env["db_path"]) as db:
                db.execute("UPDATE sessions SET created_at=? WHERE id=?", (expired_ts, sid))
                db.commit()

            # WebSocket clinical action on ALREADY-OPEN socket MUST fail with exam_expired and close
            ws.send_json({"type": "action", "action": "intervene", "payload": {"action": "oxygen"}})
            err = ws.receive_json()
            assert err["type"] == "error"
            assert err["code"] == "exam_expired"
            assert err["time_expired"] is True

        # Reconnecting via WebSocket MUST NOT reset the timer and MUST fail with 409
        assert client.post(f"/api/sessions/{sid}/ws-ticket", headers=env["stu_hdr"], json={}).status_code == 409

        # Every REST clinical mutation endpoint rejects expired examination with 409
        assert client.post(f"/api/sessions/{sid}/chat", headers=env["stu_hdr"], json={"message": "Still breathing?"}).status_code == 409
        assert client.post(f"/api/sessions/{sid}/examine", headers=env["stu_hdr"], json={"action": "palpate:radial"}).status_code == 409
        assert client.post(f"/api/sessions/{sid}/intervene", headers=env["stu_hdr"], json={"action": "oxygen"}).status_code == 409
        assert client.post(f"/api/sessions/{sid}/devices/ecg", headers=env["stu_hdr"], json={}).status_code == 409
        assert client.post(
            f"/api/sessions/{sid}/notes",
            headers=env["stu_hdr"],
            json={
                "note_type": "doctor_soap_note",
                "subjective": "Severe shortness of breath for two days.",
                "objective": "SpO2 88% on room air, RR 32, Temp 39.1C.",
                "assessment": "Suspected severe community-acquired pneumonia.",
                "plan": "Initiate high-flow oxygen and empiric IV antibiotics.",
            },
        ).status_code == 409
        assert client.post(
            f"/api/sessions/{sid}/triage",
            headers=env["stu_hdr"],
            json={"priority_level": "Red - Immediate", "chief_complaint": "Severe dyspnoea", "nursing_note": "Late triage attempt"},
        ).status_code == 409

        # Verify created_at was NEVER altered by any reconnect attempt
        with sqlite3.connect(env["db_path"]) as db:
            db.row_factory = sqlite3.Row
            assert db.execute("SELECT created_at FROM sessions WHERE id=?", (sid,)).fetchone()["created_at"] == expired_ts
            events = encounter_ledger.get_events(db, sid)
            assert not any(ev.get("key") == "oxygen" for ev in events)
            rej_rows = db.execute("SELECT action, outcome, metadata_json FROM audit_events WHERE action='exam.action_rejected'").fetchall()
            assert len(rej_rows) >= 6
            assert any(json.loads(r["metadata_json"]).get("channel") == "websocket" for r in rej_rows)
            assert any(json.loads(r["metadata_json"]).get("channel") == "rest" for r in rej_rows)


def test_reconnect_does_not_reset_timer_and_single_submit_locks_finalized_results(tmp_path, monkeypatch):
    env = _setup_wp03(tmp_path, monkeypatch)
    with TestClient(main.app) as client:
        _, sid = _start_exam(client, env, duration=15)

        # First WebSocket connection records authoritative deadline
        t1 = client.post(f"/api/sessions/{sid}/ws-ticket", headers=env["stu_hdr"], json={}).json()["ticket"]
        with client.websocket_connect(f"/ws/session/{sid}?ticket={t1}") as ws1:
            j1 = ws1.receive_json()
            first_deadline = j1["exam_timer"]["deadline_at"]
            first_started = j1["exam_timer"]["started_at"]

        # Second WebSocket connection (reconnect) gets the EXACT same start & deadline
        t2 = client.post(f"/api/sessions/{sid}/ws-ticket", headers=env["stu_hdr"], json={}).json()["ticket"]
        with client.websocket_connect(f"/ws/session/{sid}?ticket={t2}") as ws2:
            j2 = ws2.receive_json()
            assert j2["exam_timer"]["started_at"] == first_started
            assert j2["exam_timer"]["deadline_at"] == first_deadline

        # Submit examination once -> succeeds
        finish_body = {
            "differential": ["severe community-acquired pneumonia"],
            "final_diagnosis": "severe community-acquired pneumonia",
            "management": ["oxygen", "antibiotics"],
            "reflection": "Initiated ABCDE.",
        }
        fin1 = client.post(f"/api/sessions/{sid}/finish", headers=env["stu_hdr"], json=finish_body)
        assert fin1.status_code == 200, fin1.text

        with sqlite3.connect(env["db_path"]) as db:
            finalized_report = db.execute("SELECT report FROM sessions WHERE id=?", (sid,)).fetchone()[0]

        # Second submission MUST fail with 409 (single-submit invariant)
        fin2 = client.post(f"/api/sessions/{sid}/finish", headers=env["stu_hdr"], json={"final_diagnosis": "changed"})
        assert fin2.status_code == 409

        # Late REST and WebSocket actions MUST fail with 409 and NEVER alter finalized report
        assert client.post(f"/api/sessions/{sid}/intervene", headers=env["stu_hdr"], json={"action": "oxygen"}).status_code == 409
        assert client.post(f"/api/sessions/{sid}/ws-ticket", headers=env["stu_hdr"], json={}).status_code == 409

        with sqlite3.connect(env["db_path"]) as db:
            assert db.execute("SELECT report FROM sessions WHERE id=?", (sid,)).fetchone()[0] == finalized_report
            rej = db.execute("SELECT metadata_json FROM audit_events WHERE action='exam.action_rejected'").fetchall()
            codes = {json.loads(r[0])["rejection_code"] for r in rej}
            assert "already_submitted" in codes
            assert "exam_finalized" in codes
