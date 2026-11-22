"""Phase 1 Milestone 2 tests: append-only encounter event ledger, SHA-256 hash chain,
immutability triggers, legacy backfill, lost-update prevention, and corrigenda.
"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))

import auth_routes  # noqa: E402
import encounter_ledger  # noqa: E402
import main  # noqa: E402
from identity import create_user, init_identity_schema, issue_session  # noqa: E402


# ------------------------------------------------------------------ pure SQLite ledger tests

def _mem_db() -> sqlite3.Connection:
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.execute(
        """CREATE TABLE sessions(
             id INTEGER PRIMARY KEY AUTOINCREMENT,
             learner TEXT,
             case_id TEXT,
             mode TEXT,
             created_at TEXT,
             status TEXT DEFAULT 'active',
             events TEXT DEFAULT '[]'
           )"""
    )
    encounter_ledger.init_encounter_ledger_schema(db)
    return db


def test_append_event_assigns_monotonic_seq_and_valid_hash_chain():
    db = _mem_db()
    db.execute("INSERT INTO sessions(id,learner,case_id,mode,created_at) VALUES(1,'S','respiratory-severe-001','practice','2026-11-19T08:00:00+00:00')")

    e1 = encounter_ledger.append_event(
        db, 1, {"type": "session_started", "mode": "practice"}, actor_user_id="u-1", actor_role="medical_student"
    )
    e2 = encounter_ledger.append_event(
        db, 1, {"type": "chat", "student_message": "Hello", "patient_reply": "Hi"}, actor_user_id="u-1", actor_role="medical_student"
    )
    e3 = encounter_ledger.append_event(
        db, 1, {"type": "sim_intervene", "key": "oxygen", "label": "Start supplemental oxygen"}, actor_user_id="u-1", actor_role="medical_student"
    )

    assert [e1["seq"], e2["seq"], e3["seq"]] == [1, 2, 3]
    assert e1["prev_hash"] == encounter_ledger.GENESIS_HASH
    assert e2["prev_hash"] == e1["event_hash"]
    assert e3["prev_hash"] == e2["event_hash"]

    ver = encounter_ledger.verify_encounter_ledger(db, 1)
    assert ver["valid"] is True
    assert ver["event_count"] == 3
    assert ver["head_hash"] == e3["event_hash"]
    assert ver["broken_at_seq"] is None


def test_encounter_events_are_strictly_append_only_no_update_or_delete():
    db = _mem_db()
    db.execute("INSERT INTO sessions(id,learner,case_id,mode,created_at) VALUES(1,'S','malaria-001','practice','2026-11-19T08:00:00+00:00')")
    e1 = encounter_ledger.append_event(db, 1, {"type": "sim_examine", "key": "measure:spo2", "finding": "SpO2 88%"})

    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        db.execute("UPDATE encounter_events SET event_type='tampered' WHERE event_id=?", (e1["event_id"],))

    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        db.execute("DELETE FROM encounter_events WHERE event_id=?", (e1["event_id"],))

    entries = encounter_ledger.get_ledger_entries(db, 1)
    assert len(entries) == 1
    assert entries[0]["event_type"] == "sim_examine"


def test_hash_chain_detects_tampering_when_triggers_bypassed():
    db = _mem_db()
    db.execute("INSERT INTO sessions(id,learner,case_id,mode,created_at) VALUES(1,'S','malaria-001','practice','2026-11-19T08:00:00+00:00')")
    encounter_ledger.append_event(db, 1, {"type": "session_started"})
    e2 = encounter_ledger.append_event(db, 1, {"type": "sim_intervene", "key": "oxygen"})
    encounter_ledger.append_event(db, 1, {"type": "session_finished", "score": 90})

    # Simulate direct storage corruption by dropping the trigger in the test DB
    db.execute("DROP TRIGGER encounter_events_no_update")
    tampered_payload = json.dumps({**e2["payload"], "key": "antibiotics"}, sort_keys=True, separators=(",", ":"))
    db.execute("UPDATE encounter_events SET payload_json=? WHERE event_id=?", (tampered_payload, e2["event_id"]))

    ver = encounter_ledger.verify_encounter_ledger(db, 1)
    assert ver["valid"] is False
    assert ver["broken_at_seq"] == 2
    assert "hash mismatch" in ver["reason"].lower()


def test_legacy_sessions_events_json_is_automatically_backfilled_and_projected():
    db = _mem_db()
    legacy = [
        {"at": "2026-11-19T08:00:00+00:00", "type": "chat", "student_message": " Legacy Q "},
        {"at": "2026-11-19T08:01:00+00:00", "type": "sim_examine", "key": "inspect:general", "finding": "Alert"},
    ]
    db.execute(
        "INSERT INTO sessions(id,learner,case_id,mode,created_at,events) VALUES(7,'S','malaria-001','practice','2026-11-19T08:00:00+00:00',?)",
        (json.dumps(legacy),),
    )

    # Reading events triggers automatic backfill into encounter_events
    ev = encounter_ledger.get_events(db, 7)
    assert len(ev) == 2
    assert ev[0]["seq"] == 1 and ev[1]["seq"] == 2

    # Appending a new event chains onto seq=3
    e3 = encounter_ledger.append_event(db, 7, {"type": "sim_intervene", "key": "oxygen"})
    assert e3["seq"] == 3
    assert encounter_ledger.verify_encounter_ledger(db, 7)["valid"] is True

    projected = json.loads(db.execute("SELECT events FROM sessions WHERE id=7").fetchone()["events"])
    assert [x["seq"] for x in projected] == [1, 2, 3]


def test_interleaved_appends_never_lose_updates():
    """Two operations that loaded session_row before either wrote must both persist their events."""
    db = _mem_db()
    db.execute("INSERT INTO sessions(id,learner,case_id,mode,created_at,events) VALUES(1,'S','malaria-001','practice','2026-11-19T08:00:00+00:00','[]')")

    # Caller A and Caller B both snapshot session_row before appending
    _snapshot_a = db.execute("SELECT * FROM sessions WHERE id=1").fetchone()
    _snapshot_b = db.execute("SELECT * FROM sessions WHERE id=1").fetchone()

    encounter_ledger.append_event(db, int(_snapshot_a["id"]), {"type": "chat", "student_message": "From A"})
    encounter_ledger.append_event(db, int(_snapshot_b["id"]), {"type": "sim_examine", "key": "measure:hr"})

    events = encounter_ledger.get_events(db, 1)
    assert [e["type"] for e in events] == ["chat", "sim_examine"]
    projected = json.loads(db.execute("SELECT events FROM sessions WHERE id=1").fetchone()["events"])
    assert [e["type"] for e in projected] == ["chat", "sim_examine"]


def test_corrigendum_preserves_original_event_and_links_via_corrigendum_of():
    db = _mem_db()
    db.execute("INSERT INTO sessions(id,learner,case_id,mode,created_at) VALUES(1,'S','respiratory-severe-001','practice','2026-11-19T08:00:00+00:00')")
    orig = encounter_ledger.append_event(
        db,
        1,
        {"type": "clinical_note", "note_id": "note-1", "subjective": "Right-sided chest pain for 2 days"},
        actor_user_id="u-stu",
        actor_role="medical_student",
    )

    corr = encounter_ledger.append_corrigendum(
        db,
        1,
        target_event_id=orig["event_id"],
        reason="Clarified symptom duration with patient: cough for 4 days, dyspnoea worsened today.",
        corrected={"subjective": "4-day productive cough with right pleuritic chest pain; acute dyspnoea today."},
        actor_user_id="u-stu",
        actor_role="medical_student",
    )

    assert corr["seq"] == 2
    assert corr["event_type"] == "corrigendum"
    assert corr["corrigendum_of"] == orig["event_id"]
    assert corr["payload"]["target_seq"] == 1

    entries = encounter_ledger.get_ledger_entries(db, 1)
    assert len(entries) == 2
    # Original event at seq 1 is completely untouched
    assert entries[0]["payload"]["subjective"] == "Right-sided chest pain for 2 days"
    assert entries[1]["corrigendum_of"] == orig["event_id"]
    assert encounter_ledger.verify_encounter_ledger(db, 1)["valid"] is True


def test_corrigendum_rejects_short_reason_empty_payload_or_cross_session_target():
    db = _mem_db()
    db.execute("INSERT INTO sessions(id,learner,case_id,mode,created_at) VALUES(1,'S1','malaria-001','practice','2026-11-19T08:00:00+00:00')")
    db.execute("INSERT INTO sessions(id,learner,case_id,mode,created_at) VALUES(2,'S2','malaria-001','practice','2026-11-19T08:00:00+00:00')")
    e_s1 = encounter_ledger.append_event(db, 1, {"type": "chat", "student_message": "Hi"})

    with pytest.raises(ValueError, match="at least 5 characters"):
        encounter_ledger.append_corrigendum(db, 1, target_event_id=e_s1["event_id"], reason="bad", corrected={"a": 1})

    with pytest.raises(ValueError, match="non-empty"):
        encounter_ledger.append_corrigendum(db, 1, target_event_id=e_s1["event_id"], reason="Valid reason here", corrected={})

    with pytest.raises(LookupError, match="not found in session 2"):
        encounter_ledger.append_corrigendum(db, 2, target_event_id=e_s1["event_id"], reason="Cross session", corrected={"a": 1})


# ------------------------------------------------------------------ HTTP API integration tests

PW = "secure-hospital-password-123"


@pytest.fixture()
def ledger_api(tmp_path, monkeypatch):
    db_path = tmp_path / "encounter-ledger.db"
    monkeypatch.setattr(main, "DB_PATH", db_path)
    monkeypatch.setattr(auth_routes, "DB_PATH", db_path)
    monkeypatch.setattr(main, "APP_ENV", "development")
    monkeypatch.setenv("CORS_ORIGINS", "https://hospital.example.edu")
    main.init_db()
    with sqlite3.connect(db_path) as db:
        db.row_factory = sqlite3.Row
        init_identity_schema(db)
        db.execute(
            "INSERT OR IGNORE INTO institutions(institution_id,name,created_at) VALUES(?,?,?)",
            ("inst-ledger", "Ledger Teaching Hospital", main.now()),
        )
        stu_uid = create_user(
            db, email="stu-ledger@hospital.example.edu", display_name="Student Ledger",
            password=PW, role="medical_student", institution_id="inst-ledger",
        )
        edu_uid = create_user(
            db, email="edu-ledger@hospital.example.edu", display_name="Educator Ledger",
            password=PW, role="educator", institution_id="inst-ledger",
        )
        hdrs = {
            "student": {"Authorization": f"Bearer {issue_session(db, stu_uid)}"},
            "educator": {"Authorization": f"Bearer {issue_session(db, edu_uid)}"},
        }
        db.commit()
    with TestClient(main.app) as client:
        yield client, hdrs, db_path


def test_end_to_end_session_populates_verified_hash_chained_ledger(ledger_api):
    client, hdrs, _ = ledger_api
    stu_hdr = hdrs["student"]

    s_res = client.post("/api/sessions", headers=stu_hdr, json={"learner": "Student Ledger", "case_id": "respiratory-severe-001", "mode": "practice"})
    assert s_res.status_code == 200
    sid = s_res.json()["session_id"]

    client.post(f"/api/sessions/{sid}/chat", headers=stu_hdr, json={"message": "How long have you been short of breath?"})
    client.post(f"/api/sessions/{sid}/examine", headers=stu_hdr, json={"action": "auscultate:right_lower"})
    # Refused antibiotic attempt is also recorded in the immutable ledger
    r_block = client.post(f"/api/sessions/{sid}/intervene", headers=stu_hdr, json={"action": "antibiotics"})
    assert r_block.status_code == 409
    client.post(f"/api/sessions/{sid}/intervene", headers=stu_hdr, json={"action": "oxygen"})
    client.post(f"/api/sessions/{sid}/investigations", headers=stu_hdr, json={"test_id": "chest-xray", "indication": "Suspected right lower lobe pneumonia"})
    n_res = client.post(f"/api/sessions/{sid}/notes", headers=stu_hdr, json={"note_type": "doctor_soap_note", "subjective": "4d cough", "objective": "SpO2 88->94%", "assessment": "Severe CAP", "plan": "Ceftriaxone IV"})
    assert n_res.status_code == 200, n_res.text
    client.post(f"/api/sessions/{sid}/prescriptions", headers=stu_hdr, json={"med_id": "iv-ceftriaxone", "indication": "Severe CAP with penicillin allergy"})

    ev_res = client.get(f"/api/sessions/{sid}/events", headers=stu_hdr)
    assert ev_res.status_code == 200, ev_res.text
    body = ev_res.json()
    assert body["verification"]["valid"] is True
    entries = body["events"]
    assert [e["seq"] for e in entries] == list(range(1, len(entries) + 1))
    types = [e["event_type"] for e in entries]
    assert types == [
        "session_started",
        "chat",
        "sim_examine",
        "sim_intervene_rejected",
        "sim_intervene",
        "investigation",
        "clinical_note",
        "sim_intervene",
        "prescription",
    ]

    enc_res = client.get(f"/api/sessions/{sid}/encounter", headers=stu_hdr).json()
    assert enc_res["ledger_verification"]["valid"] is True
    assert enc_res["ledger_verification"]["event_count"] == len(entries)

    rep_res = client.get(f"/api/sessions/{sid}/replay", headers=stu_hdr).json()
    assert rep_res["ledger_verification"]["valid"] is True
    assert any(step["category"] == "patient_safety" for step in rep_res["timeline"])


def test_http_corrigendum_endpoint_appends_amendment_and_audits(ledger_api):
    client, hdrs, db_path = ledger_api
    stu_hdr = hdrs["student"]

    sid = client.post("/api/sessions", headers=stu_hdr, json={"learner": "Student Ledger", "case_id": "respiratory-severe-001", "mode": "practice"}).json()["session_id"]
    n_res = client.post(f"/api/sessions/{sid}/notes", headers=stu_hdr, json={"note_type": "doctor_soap_note", "subjective": "Initial draft note", "objective": "HR 124", "assessment": "CAP", "plan": "O2"})
    assert n_res.status_code == 200, n_res.text

    events_before = client.get(f"/api/sessions/{sid}/events", headers=stu_hdr).json()["events"]
    note_event = next(e for e in events_before if e["event_type"] == "clinical_note")

    corr_res = client.post(
        f"/api/sessions/{sid}/events/{note_event['event_id']}/corrigendum",
        headers=stu_hdr,
        json={
            "reason": "Added confirmed penicillin allergy rash history to subjective documentation.",
            "corrected": {"subjective": "4-day productive cough; penicillin allergy (rash in adolescence)."},
        },
    )
    assert corr_res.status_code == 200, corr_res.text
    corr_data = corr_res.json()
    assert corr_data["verification"]["valid"] is True
    assert corr_data["corrigendum"]["corrigendum_of"] == note_event["event_id"]

    # Original event remains untouched in ledger
    events_after = client.get(f"/api/sessions/{sid}/events", headers=stu_hdr).json()["events"]
    orig_after = next(e for e in events_after if e["event_id"] == note_event["event_id"])
    assert orig_after["payload"]["subjective"] == "Initial draft note"

    # Unknown event_id returns 404
    missing = client.post(
        f"/api/sessions/{sid}/events/ev-does-not-exist/corrigendum",
        headers=stu_hdr,
        json={"reason": "Attempting to amend missing event", "corrected": {"x": 1}},
    )
    assert missing.status_code == 404

    with sqlite3.connect(db_path) as db:
        row = db.execute("SELECT action, outcome FROM audit_events WHERE action='encounter_event.corrigendum'").fetchone()
    assert row is not None and row[1] == "success"


def test_exam_mode_ledger_redacts_hidden_case_id_for_learner(ledger_api):
    client, hdrs, _ = ledger_api
    edu_hdr, stu_hdr = hdrs["educator"], hdrs["student"]

    ex = client.post("/api/educator/exams", headers=edu_hdr, json={"title": "OSCE Exam", "case_id": "respiratory-severe-001", "duration": 20, "pass_mark": 70}).json()
    joined = client.post("/api/sessions", headers=stu_hdr, json={"learner": "Student Ledger", "case_id": "malaria-001", "mode": "exam", "exam_code": ex["code"]}).json()
    sid = joined["session_id"]

    stu_events = client.get(f"/api/sessions/{sid}/events", headers=stu_hdr).json()
    assert stu_events["verification"]["valid"] is True
    assert all("case_id" not in e["payload"] for e in stu_events["events"])
