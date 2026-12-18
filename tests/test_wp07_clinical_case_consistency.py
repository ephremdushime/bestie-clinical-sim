"""WP-07 regression tests: Clinical Content, Dialogue Consistency, and Faculty Review Governance.

Verifies every WP-07 acceptance criterion:
  1. All 12 built-in cases + scenarios carry complete WP-07 clinical metadata and pass
     full structural, physiological, medication-safety, and dialogue consistency validation.
  2. Pregnancy case (pregnancy-001) consistently reports 32 weeks gestation and second
     pregnancy across structured JSON, patient_engine, and main.patient_reply (never 34w).
  3. All additional cross-engine mismatches (malaria meds, DKA onset, urosepsis duration,
     patient identities, paediatric/pregnancy alcohol safety, scenario draft wording) are fixed.
  4. Automated validation NEVER certifies unreviewed material as faculty-approved;
     require_faculty_approval=True fails closed until documented independent clinician
     review is recorded.
  5. Forged self-approval (reviewing_clinician == clinical_author or missing reviewer/date)
     is rejected.
  6. Case authoring / generation forcibly resets draft approval_status and cannot silently
     publish unreviewed cases.
"""
from __future__ import annotations

import copy
import json
import sqlite3
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))

import case_lifecycle
import clinical_content_validator as ccv
import main
import patient_engine
from identity import create_user, init_identity_schema


def test_all_12_builtin_cases_pass_wp07_consistency_and_remain_honestly_pending_faculty_review():
    report = ccv.validate_all_builtin_cases(require_faculty_approval=False, reply_fn=main.fallback)
    assert report["total_cases"] == 12
    assert report["all_technically_consistent"] is True, {
        cid: r["errors"] for cid, r in report["cases"].items() if not r["technical_consistency_passed"]
    }
    assert report["technically_consistent_count"] == 12

    # Honest governance: NO built-in case is falsely certified as faculty-approved yet
    assert report["faculty_approved_count"] == 0
    assert report["pending_faculty_review_count"] == 12
    assert report["all_pilot_approved"] is False

    # Every case matches the WP-07 clinical review priority inventory
    for cid, expected_prio in ccv.CLINICAL_REVIEW_PRIORITY_INVENTORY.items():
        assert cid in report["cases"]
        assert report["cases"][cid]["clinical_review_priority"] == expected_prio
        assert report["cases"][cid]["pilot_approved"] is False
        assert report["cases"][cid]["approval_status"] == "pending_faculty_review"

    # Strict pilot gate MUST fail closed until faculty approval is documented
    pilot_report = ccv.validate_all_builtin_cases(require_faculty_approval=True, reply_fn=main.fallback)
    assert pilot_report["all_pilot_approved"] is False
    for cid, res in pilot_report["cases"].items():
        assert res["passed"] is False
        assert any(e["rule_id"] == "VAL-PILOT-001" for e in res["errors"])


def test_pregnancy_and_cross_engine_dialogue_consistency_regressions():
    cases = case_lifecycle.load_builtin_cases()

    # 1. Pregnancy 32 weeks & second pregnancy (explicit WP-07 defect!)
    preg = cases["pregnancy-001"]
    pmh_pe = patient_engine.generate_case_grounded_reply(preg, "Tell me about your past medical history and pregnancy.")["reply"]
    pmh_main = main.fallback(preg, "Tell me about your past medical history and pregnancy.")
    id_pe = patient_engine.generate_case_grounded_reply(preg, "What is your name?")["reply"]
    id_main = main.fallback(preg, "What is your name?")

    assert "34 weeks" not in pmh_pe.lower()
    assert "32 weeks" in pmh_pe.lower()
    assert "second pregnancy" in pmh_pe.lower()
    assert "34 weeks" not in pmh_main.lower()
    assert "grace mwangi" in id_pe.lower()
    assert "grace mwangi" in id_main.lower()

    # 2. Malaria medication history matches structured case ("have not taken any medicines today")
    mal = cases["malaria-001"]
    med_pe = patient_engine.generate_case_grounded_reply(mal, "What medicines have you taken today?")["reply"]
    med_main = main.fallback(mal, "What medicines have you taken today?")
    assert "paracetamol" not in med_pe.lower()
    assert "paracetamol" not in med_main.lower()

    # 3. Paediatric and pregnant patients never reply that they drink alcohol on weekends
    for cid in ("pediatric-001", "peds-dehydration-001", "pregnancy-001", "pph-001"):
        alc_pe = patient_engine.generate_case_grounded_reply(cases[cid], "Do you drink alcohol?")["reply"].lower()
        alc_main = main.fallback(cases[cid], "Do you drink alcohol?").lower()
        assert "occasionally" not in alc_pe and "weekend" not in alc_pe
        assert "occasionally" not in alc_main and "weekend" not in alc_main

    # 4. Trauma female patient and infant female patient have gender-consistent identities
    trauma_id = patient_engine.generate_case_grounded_reply(cases["trauma-001"], "What is your name?")["reply"]
    assert "Elena Rostova" in trauma_id
    peds_id = patient_engine.generate_case_grounded_reply(cases["peds-dehydration-001"], "What is your name?")["reply"]
    assert "Amara" in peds_id and "daughter" in peds_id.lower()


def test_validator_rejects_contradictory_dialogue_and_forged_approval():
    cases = case_lifecycle.load_builtin_cases()
    preg = copy.deepcopy(cases["pregnancy-001"])

    # Injected dialogue contradiction (34 weeks vs 32 weeks) MUST fail VAL-DLG-001
    def bad_reply_fn(_case, prompt):
        if "history" in prompt.lower():
            return "I am 34 weeks pregnant in my first pregnancy."
        return main.fallback(_case, prompt)

    bad_dlg = ccv.validate_clinical_case(preg, reply_fn=bad_reply_fn)
    assert bad_dlg["passed"] is False
    rule_ids = {e["rule_id"] for e in bad_dlg["errors"]}
    assert "VAL-DLG-001" in rule_ids
    assert "VAL-DLG-002" in rule_ids

    # Forged faculty_approved without reviewer/date MUST fail VAL-GOV-001
    forged_no_reviewer = copy.deepcopy(preg)
    forged_no_reviewer["approval_status"] = "faculty_approved"
    forged_no_reviewer["reviewing_clinician"] = None
    forged_no_reviewer["review_date"] = None
    res_no_rev = ccv.validate_clinical_case(forged_no_reviewer)
    assert res_no_rev["passed"] is False
    assert res_no_rev["pilot_approved"] is False
    assert any(e["rule_id"] == "VAL-GOV-001" for e in res_no_rev["errors"])

    # Forged self-approval (reviewing_clinician == clinical_author) MUST fail VAL-GOV-001
    forged_self = copy.deepcopy(preg)
    forged_self["approval_status"] = "faculty_approved"
    forged_self["clinical_author"] = "Dr. Same Author"
    forged_self["reviewing_clinician"] = "Dr. Same Author"
    forged_self["review_date"] = "2026-12-18"
    res_self = ccv.validate_clinical_case(forged_self)
    assert res_self["passed"] is False
    assert res_self["pilot_approved"] is False
    assert any(e["rule_id"] == "VAL-GOV-001" for e in res_self["errors"])

    # Contradictory scenario review_status ("DRAFT ... Validated") MUST fail VAL-GOV-002
    bad_scn = json.loads((Path(__file__).resolve().parents[1] / "backend" / "scenarios" / "pregnancy-001.json").read_text(encoding="utf-8"))
    bad_scn["review_status"] = "DRAFT - NOT REVIEWED BY A CLINICAL EDUCATOR. Validated physiological parameters."
    res_bad_scn = ccv.validate_clinical_case(preg, scenario=bad_scn)
    assert res_bad_scn["passed"] is False
    assert any(e["rule_id"] == "VAL-GOV-002" for e in res_bad_scn["errors"])

    # Genuine independent faculty approval passes require_faculty_approval=True
    approved_case = copy.deepcopy(preg)
    approved_case["approval_status"] = "faculty_approved"
    approved_case["reviewing_clinician"] = "Prof. A. Clinical Faculty, FRCOG"
    approved_case["review_date"] = "2026-12-18"
    ok_pilot = ccv.validate_clinical_case(approved_case, require_faculty_approval=True, reply_fn=main.fallback)
    assert ok_pilot["passed"] is True
    assert ok_pilot["pilot_approved"] is True


def test_case_generator_and_draft_authoring_cannot_silently_publish_or_self_approve(tmp_path):
    db = sqlite3.connect(tmp_path / "wp07_lifecycle.db")
    db.row_factory = sqlite3.Row
    try:
        init_identity_schema(db)
        case_lifecycle.init_case_lifecycle_schema(db)
        db.execute(
            "INSERT INTO institutions(institution_id, name, created_at) VALUES('inst-val', 'Validation Med', '2026-01-01T00:00:00+00:00')"
        )
        author_uid = create_user(
            db,
            email="author@val.edu",
            display_name="Dr Author",
            password="StrongTestPassword!2026",
            role="educator",
            institution_id="inst-val",
        )
        db.commit()

        actor = {"user_id": author_uid, "display_name": "Dr Author", "role": "educator", "institution_id": "inst-val"}
        cases = case_lifecycle.load_builtin_cases()
        smuggled = copy.deepcopy(cases["pregnancy-001"])
        smuggled["id"] = "gen-smuggled-001"
        smuggled["lifecycle_status"] = "published"
        smuggled["approval_status"] = "faculty_approved"
        smuggled["reviewing_clinician"] = "Fake Reviewer"
        smuggled["review_date"] = "2026-12-18"

        saved = case_lifecycle.author_case_draft(
            db, actor=actor, case_payload=smuggled, source_mode="generated_candidate"
        )
        db.commit()

        # Draft MUST forcibly strip smuggled approval/publication fields
        assert saved["lifecycle_status"] == "draft"
        payload = saved["case"]
        assert payload["lifecycle_status"] == "draft"
        assert payload["approval_status"] == "draft"
        assert payload["reviewing_clinician"] is None
        assert payload["review_date"] is None

        # Attempting direct publish from draft MUST raise CaseLifecycleError
        with pytest.raises(case_lifecycle.CaseLifecycleError):
            case_lifecycle.publish_case(
                db,
                actor=actor,
                case_id="gen-smuggled-001",
                publication_notes="Bypass attempt",
                next_version_fn=lambda _c, _id: "1.0.0",
                rubric_def_fn=lambda: {"version": "1.0.0"},
                rubric_version="1.0.0",
            )
    finally:
        db.close()
