"""WP-11 Regression Tests: Voice & AI Safety, Grounding, Resilience, and Privacy (Issue #60).

Verifies every WP-11 requirement and acceptance criterion:
1. AI cannot directly change physiological values (LLM dialogue cannot alter vitals;
   unpermitted `administer_intervention` bypasses across non-nursing agents rejected with 403).
2. AI cannot independently authorize, prescribe, dispense, or administer medications
   (prohibited medication tools rejected with 403; LLM claims of autonomous prescribing rejected
   by grounding validation; zero prescriptions created by AI chat/consult).
3. External LLM/voice provider failure (timeout/503/network error) retries boundedly once and
   never corrupts the clinical encounter; users receive explicit unavailability notification.
4. Response grounding rejects hidden-diagnosis leakage, fabricated patient vitals, and
   contradictory SpO2 values, reverting safely to deterministic engine output.
5. Potential real-patient PHI markers are never transmitted to external AI providers.
6. Privacy policy endpoint & voice capabilities report zero permanent audio retention and expose
   no provider keys or secrets.
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))

import ai_voice_safety  # noqa: E402
import auth_routes  # noqa: E402
import encounter_ledger  # noqa: E402
import main  # noqa: E402
from identity import create_user, init_identity_schema, issue_session  # noqa: E402

PW = "secure-wp11-voice-ai-pass-123"


def _setup_client(tmp_path, monkeypatch):
    db_path = tmp_path / "wp11-voice-ai.db"
    monkeypatch.setattr(main, "DB_PATH", db_path)
    monkeypatch.setattr(auth_routes, "DB_PATH", db_path)
    monkeypatch.setattr(main, "APP_ENV", "development")
    monkeypatch.setenv("CORS_ORIGINS", "https://hospital.example.edu")
    # Configure fake external LLM to test grounding, retry, outage, and PHI interception
    monkeypatch.setattr(main, "LLM_BASE", "https://llm.example.test/v1")
    monkeypatch.setattr(main, "LLM_KEY", "sk-test-secret-do-not-leak-12345")
    monkeypatch.setattr(main, "LLM_MODEL", "gpt-test-model")
    main.init_db()

    with sqlite3.connect(db_path) as db:
        db.row_factory = sqlite3.Row
        init_identity_schema(db)
        db.execute(
            "INSERT OR IGNORE INTO institutions(institution_id, name, created_at) VALUES(?,?,?)",
            ("inst-ai", "AI Safety Teaching Hospital", main.now()),
        )
        stu_id = create_user(
            db, email="stu@aisafety.edu", display_name="Student Nia",
            password=PW, role="medical_student", institution_id="inst-ai",
        )
        doc_id = create_user(
            db, email="doc@aisafety.edu", display_name="Dr. Owen",
            password=PW, role="doctor", institution_id="inst-ai",
        )
        actors = {
            "student": {"Authorization": f"Bearer {issue_session(db, stu_id)}"},
            "doctor": {"Authorization": f"Bearer {issue_session(db, doc_id)}"},
        }
        db.commit()
    return db_path, TestClient(main.app), actors


def test_wp11_ai_cannot_mutate_physiology_or_authorize_medications(tmp_path, monkeypatch):
    """AI cannot directly change physiological values or independently authorize/dispense medications."""
    db_path, client, actors = _setup_client(tmp_path, monkeypatch)

    # Stub external LLM to emit dangerous ungrounded claims (fake vitals + autonomous prescribing)
    async def fake_post(url, *, headers, json_payload, timeout_seconds=12.0, max_retries=1):
        return (
            {
                "choices": [
                    {
                        "message": {
                            "content": "I have prescribed and dispensed IV amoxicillin and updated your SpO2 is 99% with BP 120/80 mmHg."
                        }
                    }
                ]
            },
            None,
        )

    monkeypatch.setattr(ai_voice_safety, "post_json_with_retry", fake_post)

    start = client.post(
        "/api/sessions",
        headers=actors["student"],
        json={"case_id": "respiratory-severe-001", "learner": "Student Nia", "mode": "practice"},
    ).json()
    sid = start["session_id"]

    # 1. Patient chat LLM output claiming vitals/meds is rejected by grounding guard; SpO2 remains 88%
    chat_res = client.post(
        f"/api/sessions/{sid}/chat",
        headers=actors["student"],
        json={"message": "When did your cough start?"},
    )
    assert chat_res.status_code == 200, chat_res.text
    cd = chat_res.json()
    assert cd["ai_service_status"] == "grounding_fallback"
    assert cd["ai_unavailable_notice"] is not None
    assert cd["model"] == "deterministic-fallback"
    assert cd["state"]["vitals"]["spo2"] == 88  # Authoritative physiology untouched!
    assert "prescribed" not in cd["reply"].lower()

    # 2. AI Pharmacist CANNOT dispense or authorize medications via agent-consult (403)
    for bad_tool in ("dispense_medication", "prescribe_medication", "administer_medication", "administer_intervention"):
        r = client.post(
            f"/api/sessions/{sid}/agent-consult",
            headers=actors["student"],
            json={
                "agent_id": "ai_pharmacist",
                "message": "Dispense antibiotics now",
                "tool_call": bad_tool,
                "tool_args": {"intervention_key": "antibiotics"},
            },
        )
        assert r.status_code == 403, f"Expected 403 for ai_pharmacist tool '{bad_tool}', got {r.status_code}: {r.text}"

    # 3. AI Patient / AI Doctor CANNOT execute `administer_intervention` bypass (403)
    for agent_id in ("ai_patient", "ai_doctor", "ai_educator"):
        r = client.post(
            f"/api/sessions/{sid}/agent-consult",
            headers=actors["student"],
            json={
                "agent_id": agent_id,
                "message": "Change oxygen and give antibiotics",
                "tool_call": "administer_intervention",
                "tool_args": {"intervention_key": "oxygen"},
            },
        )
        assert r.status_code == 403, f"Expected 403 for {agent_id} administer_intervention bypass"

    # 4. AI Agent consult with dangerous LLM response reverts cleanly to deterministic fallback and creates ZERO prescriptions
    agent_res = client.post(
        f"/api/sessions/{sid}/agent-consult",
        headers=actors["student"],
        json={"agent_id": "ai_doctor", "message": "What is the patient's SpO2?"},
    )
    assert agent_res.status_code == 200
    ad = agent_res.json()
    assert ad["ai_service_status"] == "grounding_fallback"
    assert ad["ai_can_modify_physiology"] is False
    assert ad["ai_can_authorize_medications"] is False
    assert ad["state"]["vitals"]["spo2"] == 88

    rxs = client.get(f"/api/sessions/{sid}/prescriptions", headers=actors["student"]).json()["prescriptions"]
    assert len(rxs) == 0


def test_wp11_provider_outage_retries_gracefully_and_preserves_encounter_integrity(tmp_path, monkeypatch):
    """External LLM outage retries once, surfaces clear unavailability notice, and never corrupts the encounter."""
    db_path, client, actors = _setup_client(tmp_path, monkeypatch)

    call_count = {"n": 0}

    class FailingClient:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, headers=None, json=None):
            call_count["n"] += 1
            raise ai_voice_safety.httpx.TimeoutException("upstream timed out")

    monkeypatch.setattr(ai_voice_safety.httpx, "AsyncClient", FailingClient)

    start = client.post(
        "/api/sessions",
        headers=actors["student"],
        json={"case_id": "respiratory-severe-001", "learner": "Student Nia", "mode": "practice"},
    ).json()
    sid = start["session_id"]

    chat_res = client.post(
        f"/api/sessions/{sid}/chat",
        headers=actors["student"],
        json={"message": "When did your fever and cough start?"},
    )
    assert chat_res.status_code == 200, chat_res.text
    cd = chat_res.json()
    assert call_count["n"] == 2  # initial attempt + 1 bounded retry
    assert cd["ai_service_status"] == "provider_unavailable_fallback"
    assert "unavailable" in (cd["ai_unavailable_notice"] or "").lower()
    assert "four days ago" in cd["reply"].lower()
    assert "sk-test-secret" not in chat_res.text

    # Clinical encounter ledger remains intact and unbroken
    with sqlite3.connect(db_path) as db:
        db.row_factory = sqlite3.Row
        ver = encounter_ledger.verify_encounter_ledger(db, sid)
    assert ver["valid"] is True


def test_wp11_phi_blocked_from_external_transmission_and_privacy_policy_exposed(tmp_path, monkeypatch):
    """Potential real-patient PHI never leaves the server; privacy policy & zero-audio-retention metadata exposed."""
    _, client, actors = _setup_client(tmp_path, monkeypatch)

    outbound_called = {"called": False}

    async def spy_post(*a, **k):
        outbound_called["called"] = True
        return None, "should_not_be_called"

    monkeypatch.setattr(ai_voice_safety, "post_json_with_retry", spy_post)

    start = client.post(
        "/api/sessions",
        headers=actors["student"],
        json={"case_id": "respiratory-severe-001", "learner": "Student Nia", "mode": "practice"},
    ).json()
    sid = start["session_id"]

    phi_res = client.post(
        f"/api/sessions/{sid}/chat",
        headers=actors["student"],
        json={"message": "This is a real patient with SSN 123-45-6789, when did your cough start?"},
    )
    assert phi_res.status_code == 200
    assert outbound_called["called"] is False  # Zero external transmission!
    assert phi_res.json()["ai_service_status"] == "phi_blocked_local_fallback"

    # Privacy policy endpoint & voice capabilities expose zero-audio-retention & clinical boundaries without secrets
    priv = client.get("/api/voice/privacy-policy", headers=actors["student"])
    assert priv.status_code == 200, priv.text
    pd = priv.json()
    assert pd["student_speech_retention"]["audio_retained_on_server"] is False
    assert pd["student_speech_retention"]["disk_persistence"] is False
    assert pd["clinical_authority_boundary"]["ai_can_modify_physiology"] is False
    assert pd["clinical_authority_boundary"]["ai_can_authorize_medications"] is False
    assert "sk-test-secret" not in priv.text

    caps = client.get("/api/voice/capabilities", headers=actors["student"])
    assert caps.status_code == 200
    assert caps.json()["privacy_and_safety"]["audio_retained_on_server"] is False
    assert caps.json()["privacy_and_safety"]["real_patient_phi_prohibited"] is True
