"""WP-04 Regression Tests — Fail-Closed Case Snapshot Handling (Issue #54).

Verifies every WP-04 acceptance criterion across ALL affected routes:
  1. Missing snapshot -> HTTP 409 on /state, /examine, /intervene, /devices/ecg,
     /devices/abg, /devices/defibrillator, /finish, and /multiplayer/state.
  2. Corrupted snapshot JSON -> HTTP 409 (never substitutes live CASES).
  3. Wrong snapshot content_hash -> HTTP 409 (never substitutes live CASES).
  4. Session flagged `integrity_status='investigation_required'` with original
     `encounter_events` history 100% preserved intact.
  5. Mutating live `CASES` in memory after examination start does NOT affect the
     active examination because the original pinned snapshot remains authoritative.
"""
from __future__ import annotations

import copy
import json
import sqlite3
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))

import auth_routes
import encounter_ledger
import main
from identity import create_user, init_identity_schema, issue_session


def _setup_wp04(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    tmp_path.mkdir(parents=True, exist_ok=True)
    db_path = tmp_path / "wp04_snapshots.db"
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
        "edu_hdr": {"Authorization": f"Bearer {tok_edu}"},
        "stu_hdr": {"Authorization": f"Bearer {tok_stu}"},
    }


def _start_exam_with_event(client: TestClient, env: dict) -> tuple[int, int]:
    ex = client.post(
        "/api/educator/exams",
        headers=env["edu_hdr"],
        json={"title": "Snapshot Reproducibility Exam", "case_id": "respiratory-severe-001", "duration": 20, "pass_mark": 70},
    )
    assert ex.status_code == 200, ex.text
    started = client.post(
        "/api/sessions",
        headers=env["stu_hdr"],
        json={"case_id": "respiratory-severe-001", "mode": "exam", "exam_code": ex.json()["code"]},
    )
    assert started.status_code == 200, started.text
    sid = int(started.json()["session_id"])

    # Record a valid pre-corruption event to prove event history is preserved
    r = client.post(f"/api/sessions/{sid}/examine", headers=env["stu_hdr"], json={"action": "inspect:general"})
    assert r.status_code == 200, r.text
    with sqlite3.connect(env["db_path"]) as db:
        db.row_factory = sqlite3.Row
        event_count = len(encounter_ledger.get_events(db, sid))
    assert event_count >= 2
    return sid, event_count


def _assert_all_affected_routes_return_409(client: TestClient, sid: int, headers: dict[str, str]):
    assert client.get(f"/api/sessions/{sid}/state", headers=headers).status_code == 409
    assert client.get(f"/api/sessions/{sid}/multiplayer/state", headers=headers).status_code == 409
    assert client.post(f"/api/sessions/{sid}/examine", headers=headers, json={"action": "palpate:radial"}).status_code == 409
    assert client.post(f"/api/sessions/{sid}/intervene", headers=headers, json={"action": "oxygen"}).status_code == 409
    assert client.post(f"/api/sessions/{sid}/devices/ecg", headers=headers, json={}).status_code == 409
    assert client.post(f"/api/sessions/{sid}/devices/abg", headers=headers, json={}).status_code == 409
    assert client.post(
        f"/api/sessions/{sid}/devices/defibrillator",
        headers=headers,
        json={"action": "analyze", "energy_joules": 150},
    ).status_code == 409
    assert client.post(f"/api/sessions/{sid}/finish", headers=headers, json={}).status_code == 409


def test_missing_corrupt_and_wrong_hash_snapshots_fail_closed_across_all_routes(tmp_path, monkeypatch):
    # 1. Missing pinned snapshot
    env1 = _setup_wp04(tmp_path / "missing", monkeypatch)
    with TestClient(main.app) as client:
        sid, before_count = _start_exam_with_event(client, env1)
        with sqlite3.connect(env1["db_path"]) as db:
            db.execute("DELETE FROM case_versions WHERE case_id='respiratory-severe-001'")
            db.commit()
        _assert_all_affected_routes_return_409(client, sid, env1["stu_hdr"])
        with sqlite3.connect(env1["db_path"]) as db:
            db.row_factory = sqlite3.Row
            row = db.execute("SELECT integrity_status, integrity_reason FROM sessions WHERE id=?", (sid,)).fetchone()
            assert row["integrity_status"] == "investigation_required"
            assert row["integrity_reason"]
            assert len(encounter_ledger.get_events(db, sid)) == before_count

    # 2. Corrupted JSON payload
    env2 = _setup_wp04(tmp_path / "corrupt", monkeypatch)
    with TestClient(main.app) as client:
        sid, before_count = _start_exam_with_event(client, env2)
        with sqlite3.connect(env2["db_path"]) as db:
            db.execute("UPDATE case_versions SET payload='{broken-json' WHERE case_id='respiratory-severe-001'")
            db.commit()
        _assert_all_affected_routes_return_409(client, sid, env2["stu_hdr"])
        with sqlite3.connect(env2["db_path"]) as db:
            db.row_factory = sqlite3.Row
            assert db.execute("SELECT integrity_status FROM sessions WHERE id=?", (sid,)).fetchone()["integrity_status"] == "investigation_required"
            assert len(encounter_ledger.get_events(db, sid)) == before_count

    # 3. Wrong content_hash (tampered digest)
    env3 = _setup_wp04(tmp_path / "badhash", monkeypatch)
    with TestClient(main.app) as client:
        sid, before_count = _start_exam_with_event(client, env3)
        with sqlite3.connect(env3["db_path"]) as db:
            db.execute("UPDATE case_versions SET content_hash='deadbeef' WHERE case_id='respiratory-severe-001'")
            db.commit()
        _assert_all_affected_routes_return_409(client, sid, env3["stu_hdr"])
        with sqlite3.connect(env3["db_path"]) as db:
            db.row_factory = sqlite3.Row
            assert db.execute("SELECT integrity_status FROM sessions WHERE id=?", (sid,)).fetchone()["integrity_status"] == "investigation_required"
            assert len(encounter_ledger.get_events(db, sid)) == before_count


def test_changed_live_case_after_exam_start_keeps_original_pinned_snapshot(tmp_path, monkeypatch):
    env = _setup_wp04(tmp_path / "drift", monkeypatch)
    original_case = copy.deepcopy(main.CASES["respiratory-severe-001"])
    try:
        with TestClient(main.app) as client:
            sid, _ = _start_exam_with_event(client, env)

            # Mutate the live built-in CASES definition AFTER the examination started
            mutated = copy.deepcopy(original_case)
            mutated["diagnosis"] = "COMPLETELY DIFFERENT LIVE CASE"
            mutated["age"] = 99
            monkeypatch.setitem(main.CASES, "respiratory-severe-001", mutated)

            # Active exam session MUST continue reading its original pinned snapshot
            m_state = client.get(f"/api/sessions/{sid}/multiplayer/state", headers=env["stu_hdr"])
            assert m_state.status_code == 200, m_state.text
            assert m_state.json()["patient"]["age"] == original_case["age"]
            assert m_state.json()["patient"]["age"] != 99

            # Final submission grades against the original pinned diagnosis, not mutated live CASES
            fin = client.post(
                f"/api/sessions/{sid}/finish",
                headers=env["stu_hdr"],
                json={"final_diagnosis": original_case["diagnosis"]},
            )
            assert fin.status_code == 200, fin.text
            with sqlite3.connect(env["db_path"]) as db:
                report = json.loads(db.execute("SELECT report FROM sessions WHERE id=?", (sid,)).fetchone()[0])
            assert report["hidden_case_diagnosis"] == original_case["diagnosis"]
            assert report["hidden_case_diagnosis"] != "COMPLETELY DIFFERENT LIVE CASE"
    finally:
        main.CASES["respiratory-severe-001"] = original_case
