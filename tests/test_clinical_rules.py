"""Milestone 1 tests: authoritative allergy truth + intervention safety validation.

Covers (a) the pure rule layer and (b) the HTTP behaviour of POST /api/sessions/{id}/intervene
for the flagship respiratory case, including audit-event recording and debrief flags.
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
import clinical_rules  # noqa: E402
import main  # noqa: E402
import simulation  # noqa: E402
from identity import create_user, init_identity_schema, issue_session  # noqa: E402

FLAGSHIP = "respiratory-severe-001"
NKDA_SEPSIS = "sepsis-urosepsis-001"


# ---------------------------------------------------------------- pure rule layer

def _scn(**intervention_overrides):
    base = {
        "interventions": {
            "antibiotics": {
                "label": "Empiric IV antibiotics",
                "allergy_sensitive_classes": ["penicillin"],
                "unspecified_agent_policy": "block_if_allergic",
                **intervention_overrides,
            },
            "oxygen": {"label": "Oxygen"},
        },
        "patient": {"allergies": [{"substance": "Penicillin", "classes": ["Penicillin"], "reaction": "rash"}]},
    }
    return base


def test_structured_allergy_blocks_unspecified_agent():
    verdict = clinical_rules.validate_intervention(_scn(), {}, "antibiotics")
    assert verdict.allowed is False
    assert verdict.code == clinical_rules.CODE_AGENT_UNSPECIFIED_ALLERGY
    assert "penicillin" in verdict.message.lower()
    assert verdict.rule_id == "antibiotics:allergy-unspecified-agent"


def test_non_sensitive_intervention_is_allowed_even_when_allergic():
    assert clinical_rules.validate_intervention(_scn(), {}, "oxygen").allowed is True


def test_no_documented_allergy_allows_intervention():
    scn = _scn()
    scn["patient"] = {"allergies": []}
    assert clinical_rules.validate_intervention(scn, {}, "antibiotics").allowed is True


def test_unrelated_allergy_does_not_block():
    scn = _scn()
    scn["patient"] = {"allergies": [{"substance": "latex", "classes": ["latex"]}]}
    assert clinical_rules.validate_intervention(scn, {}, "antibiotics").allowed is True


def test_verdict_is_deterministic():
    a = clinical_rules.validate_intervention(_scn(), {}, "antibiotics")
    b = clinical_rules.validate_intervention(_scn(), {}, "antibiotics")
    assert a == b


def test_free_text_history_cannot_create_an_allergy():
    case = {"facts": {"history": "I am allergic to penicillin."}}
    scn = {"interventions": {}}  # no structured patient block, no case.allergies
    assert clinical_rules.documented_allergies(case, scn) == []


def test_case_free_text_allergy_field_is_parsed_when_no_structured_record():
    case = {"allergies": "Penicillin (rash), latex"}
    got = clinical_rules.documented_allergies(case, {})
    assert [a["substance"] for a in got] == ["penicillin", "latex"]
    assert got[0]["reaction"] == "rash"


@pytest.mark.parametrize("text", ["NKDA", "No known drug allergies", "no known allergies", ""])
def test_nkda_markers_yield_no_allergies(text):
    assert clinical_rules.documented_allergies({"allergies": text}, {}) == []


def test_structured_record_takes_precedence_over_case_text():
    case = {"allergies": "NKDA"}
    scn = {"patient": {"allergies": [{"substance": "penicillin"}]}}
    assert [a["substance"] for a in clinical_rules.documented_allergies(case, scn)] == ["penicillin"]


def test_rejection_event_shape():
    verdict = clinical_rules.validate_intervention(_scn(), {}, "antibiotics")
    event = verdict.as_event("antibiotics")
    assert event["type"] == clinical_rules.REJECTED_EVENT_TYPE == "sim_intervene_rejected"
    assert event["key"] == "antibiotics" and event["allergies"] == ["penicillin"]
    assert event["rules_version"] == clinical_rules.RULES_VERSION


def test_flagship_scenario_data_declares_the_rule():
    scn = simulation.load_scenarios()[FLAGSHIP]
    assert [a["substance"] for a in clinical_rules.documented_allergies({}, scn)] == ["penicillin"]
    assert scn["interventions"]["antibiotics"]["unspecified_agent_policy"] == "block_if_allergic"


def test_replay_ignores_rejected_events_so_physiology_is_unchanged():
    scn = simulation.load_scenarios()[FLAGSHIP]
    rejected = clinical_rules.validate_intervention(scn, {}, "antibiotics").as_event("antibiotics")
    clean = simulation.replay(scn, [])
    after = simulation.replay(scn, [rejected])
    assert after["done"] == clean["done"] == {}
    assert after["clock"] == clean["clock"]


def test_evidence_surfaces_rejected_attempt_as_safety_flag():
    scn = simulation.load_scenarios()[FLAGSHIP]
    rejected = clinical_rules.validate_intervention(scn, {}, "antibiotics").as_event("antibiotics")
    ev = simulation.evidence(scn, [rejected])
    assert ev["safety_events"] and ev["safety_events"][0]["code"] == "AGENT_UNSPECIFIED_ALLERGY"
    assert any("allerg" in f["text"].lower() for f in ev["scenario_flags"])
    assert not any(t["type"] == "sim_intervene" for t in ev["timeline"])


# ---------------------------------------------------------------- HTTP behaviour

PW = "secure-hospital-password-123"


@pytest.fixture()
def api(tmp_path, monkeypatch):
    db_path = tmp_path / "clinical-rules.db"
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
            ("inst-rules", "Rules Test Hospital", main.now()),
        )
        uid = create_user(
            db, email="student-rules@hospital.example.edu", display_name="Student R",
            password=PW, role="medical_student", institution_id="inst-rules",
        )
        headers = {"Authorization": f"Bearer {issue_session(db, uid)}"}
        db.commit()
    with TestClient(main.app) as client:
        yield client, headers, db_path


def _start(client, headers, case_id):
    res = client.post("/api/sessions", headers=headers, json={"learner": "S", "case_id": case_id, "mode": "practice"})
    assert res.status_code == 200, res.text
    body = res.json()
    return body["session_id"], {**headers, **({"X-Session-Token": body["session_token"]} if body.get("session_token") else {})}


def _events(db_path, sid):
    with sqlite3.connect(db_path) as db:
        return json.loads(db.execute("SELECT events FROM sessions WHERE id=?", (sid,)).fetchone()[0] or "[]")


def test_unspecified_antibiotic_is_refused_for_penicillin_allergic_patient(api):
    client, headers, db_path = api
    sid, hdr = _start(client, headers, FLAGSHIP)
    before = client.get(f"/api/sessions/{sid}/state", headers=hdr).json()

    res = client.post(f"/api/sessions/{sid}/intervene", headers=hdr, json={"action": "antibiotics"})
    assert res.status_code == 409, res.text
    assert "penicillin" in res.json()["detail"].lower()

    after = client.get(f"/api/sessions/{sid}/state", headers=hdr).json()
    assert "antibiotics" not in after["done_interventions"]
    assert after["vitals"] == before["vitals"]  # physiology untouched
    assert after["clock"] == before["clock"]    # no simulated time consumed

    rejected = [e for e in _events(db_path, sid) if e.get("type") == "sim_intervene_rejected"]
    assert len(rejected) == 1 and rejected[0]["key"] == "antibiotics"
    assert not any(e.get("type") == "sim_intervene" for e in _events(db_path, sid))


def test_repeated_refusals_are_each_recorded_never_silently_dropped(api):
    client, headers, db_path = api
    sid, hdr = _start(client, headers, FLAGSHIP)
    for _ in range(2):
        assert client.post(f"/api/sessions/{sid}/intervene", headers=hdr, json={"action": "antibiotics"}).status_code == 409
    assert sum(e.get("type") == "sim_intervene_rejected" for e in _events(db_path, sid)) == 2


def test_valid_interventions_still_work_for_flagship_case(api):
    client, headers, db_path = api
    sid, hdr = _start(client, headers, FLAGSHIP)
    res = client.post(f"/api/sessions/{sid}/intervene", headers=hdr, json={"action": "oxygen"})
    assert res.status_code == 200, res.text
    assert res.json()["state"]["vitals"]["spo2"] > 88


def test_unspecified_antibiotic_still_allowed_for_patient_without_allergy(api):
    client, headers, db_path = api
    sid, hdr = _start(client, headers, NKDA_SEPSIS)
    res = client.post(f"/api/sessions/{sid}/intervene", headers=hdr, json={"action": "antibiotics"})
    assert res.status_code == 200, res.text
    state = client.get(f"/api/sessions/{sid}/state", headers=hdr).json()
    assert "antibiotics" in state["done_interventions"]


def test_unsupported_intervention_is_still_422(api):
    client, headers, db_path = api
    sid, hdr = _start(client, headers, FLAGSHIP)
    assert client.post(f"/api/sessions/{sid}/intervene", headers=hdr, json={"action": "not-a-thing"}).status_code == 422


def test_debrief_flags_the_refused_attempt_as_a_safety_event(api):
    client, headers, db_path = api
    sid, hdr = _start(client, headers, FLAGSHIP)
    client.post(f"/api/sessions/{sid}/intervene", headers=hdr, json={"action": "antibiotics"})
    fin = client.post(f"/api/sessions/{sid}/finish", headers=hdr, json={
        "differential": ["pneumonia", "sepsis"], "final_diagnosis": "severe pneumonia",
        "management": ["oxygen", "escalate to senior"], "reflection": "reviewed",
    })
    assert fin.status_code == 200, fin.text
    flags = " ".join(fin.json().get("critical_flags", [])).lower()
    assert "allerg" in flags


def test_case_dialogue_facts_agree_with_structured_allergy():
    case = main.CASES[FLAGSHIP]
    history = case["facts"]["history"].lower()
    assert "penicillin" in history or "amoxicillin" in history
    assert "do not know of any medicine allergies" not in history
    assert "penicillin" in case["allergies"].lower()


def test_pharmacy_path_blocks_penicillin_with_a_single_allergy_flag(api):
    client, headers, db_path = api
    sid, hdr = _start(client, headers, FLAGSHIP)
    res = client.post(f"/api/sessions/{sid}/prescriptions", headers=hdr,
                      json={"med_id": "iv-co-amoxiclav", "indication": "Community acquired pneumonia"})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "blocked_contraindicated"
    allergy_flags = [f for f in body["safety_flags"] if "allerg" in f.lower()]
    assert len(allergy_flags) == 1, allergy_flags
