"""BVIE WP3 Tests — Clinical Transcription Correction, Semantic Preservation & Approval Gate."""
from __future__ import annotations

import sys
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import main as app_main  # noqa: E402
from identity import create_user, init_identity_schema, issue_session  # noqa: E402
from voice.correction import correct_clinical_transcript, verify_semantic_safety  # noqa: E402


def _make_auth_clients(tmp_path, monkeypatch):
    monkeypatch.setattr(app_main, "DB_PATH", tmp_path / "bvie_wp3.db")
    monkeypatch.setattr(app_main, "APP_ENV", "development")
    app_main.init_db()
    with app_main.conn() as db:
        init_identity_schema(db)
        db.execute(
            "INSERT OR IGNORE INTO institutions(institution_id,name,created_at) VALUES(?,?,?)",
            ("inst-c1", "Clinic 1", app_main.now()),
        )
        db.execute(
            "INSERT OR IGNORE INTO institutions(institution_id,name,created_at) VALUES(?,?,?)",
            ("inst-c2", "Clinic 2", app_main.now()),
        )
        u1 = create_user(
            db,
            email="u1@clinic1.edu",
            display_name="Learner 1",
            password="CorrectionPassword123!",
            role="medical_student",
            institution_id="inst-c1",
        )
        u2 = create_user(
            db,
            email="u2@clinic2.edu",
            display_name="Learner 2",
            password="CorrectionPassword123!",
            role="medical_student",
            institution_id="inst-c2",
        )
        t1 = issue_session(db, u1)
        t2 = issue_session(db, u2)
        db.commit()
    c1 = TestClient(app_main.app)
    c1.headers.update({"Authorization": f"Bearer {t1}"})
    c2 = TestClient(app_main.app)
    c2.headers.update({"Authorization": f"Bearer {t2}"})
    return c1, c2


def test_repairs_clinical_asr_errors_while_flagging_medications_and_vitals():
    res = correct_clinical_transcript(
        raw_transcript="patient has severe dis nea, sp o2 88%, bp 92/58 mmHg, started levo floxacin 500 mg iv and oxygen 15 liters per minute",
        language="en",
        clinical_context="clinical_note",
        mode="practice",
    )
    corrected = res["corrected_transcript"]
    assert "dyspnoea" in corrected
    assert "SpO2 88%" in corrected
    assert "92/58 mmHg" in corrected
    assert "levofloxacin 500 mg" in corrected
    assert "15 L/min" in corrected
    assert corrected[0].isupper() and corrected.endswith(".")
    assert res["approval_required"] is True
    assert res["safety_checks"]["negations_preserved"] is True
    assert res["safety_checks"]["numbers_and_units_preserved"] is True
    assert res["safety_checks"]["medication_terms_flagged"] is True
    assert res["safety_checks"]["no_clinical_advice_generated"] is True

    categories = {u["category"] for u in res["uncertain_terms"]}
    assert "medication" in categories
    assert "dosage_or_vital" in categories
    assert len(res["material_changes"]) >= 3


def test_strictly_preserves_negations_and_never_silently_normalizes_doses():
    raw = "Patient has no chest pain, denies penicillin allergy, without fever, given 0.5 g paracetamol and 10 mL/kg saline"
    res = correct_clinical_transcript(
        raw_transcript=raw,
        language="en",
        clinical_context="sbar_background",
        mode="exam",
    )
    corrected = res["corrected_transcript"]
    # Exact negations preserved
    assert "no chest pain" in corrected.lower()
    assert "denies penicillin allergy" in corrected.lower()
    assert "without fever" in corrected.lower()
    # Exact doses and units preserved — NEVER converted (0.5 g must NOT become 500 mg!)
    assert "0.5 g" in corrected
    assert "500 mg" not in corrected
    assert "10 mL/kg" in corrected
    assert res["safety_checks"]["negations_preserved"] is True
    assert res["safety_checks"]["numbers_and_units_preserved"] is True
    assert res["safety_checks"]["exam_safe"] is True
    neg_flags = [u for u in res["uncertain_terms"] if u["category"] == "negation"]
    assert len(neg_flags) >= 2


def test_semantic_safety_validator_rejects_dropped_negations_or_altered_doses():
    orig = "Patient has no chest pain and received 0.5 g IV ceftriaxone."
    # Dropped negation must fail safety check
    bad_neg = verify_semantic_safety(orig, "Patient has chest pain and received 0.5 g IV ceftriaxone.")
    assert bad_neg["negations_preserved"] is False
    assert bad_neg["safe"] is False

    # Silently converted dose must fail safety check
    bad_dose = verify_semantic_safety(orig, "Patient has no chest pain and received 500 mg IV ceftriaxone.")
    assert bad_dose["numbers_and_units_preserved"] is False
    assert bad_dose["safe"] is False

    # Hallucinated extra clinical advice must fail bounded expansion check
    hallucinated = verify_semantic_safety(
        "Patient has no chest pain.",
        "Patient has no chest pain. Consider pulmonary embolism, order CTPA, start heparin immediately, and escalate to ICU.",
    )
    assert hallucinated["bounded_expansion"] is False
    assert hallucinated["safe"] is False


def test_question_punctuation_and_endpoint_auth_and_tenant_isolation(tmp_path, monkeypatch):
    c1, c2 = _make_auth_clients(tmp_path, monkeypatch)

    sess = c1.post("/api/sessions", json={"learner": "L1", "case_id": "respiratory-severe-001", "mode": "practice"}).json()
    sid = sess["session_id"]

    # Unauthenticated blocked
    assert TestClient(app_main.app).post("/api/voice/correct", json={"raw_transcript": "do you have fever"}).status_code == 401

    # Cross-tenant session scope blocked
    cross = c2.post("/api/voice/correct", json={"raw_transcript": "do you have fever", "session_id": sid})
    assert cross.status_code in (403, 404)

    # Authorized caller receives punctuated question and approval gate flag
    ok = c1.post(
        "/api/voice/correct",
        json={
            "raw_transcript": "do you have any pleur itic chest pain or hemo ptysis",
            "clinical_context": "patient_question",
            "mode": "exam",
            "session_id": sid,
        },
    )
    assert ok.status_code == 200
    body = ok.json()
    assert body["corrected_transcript"] == "Do you have any pleuritic chest pain or haemoptysis?"
    assert body["approval_required"] is True
    assert body["safety_checks"]["exam_safe"] is True
