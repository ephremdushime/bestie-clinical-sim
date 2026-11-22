"""Phase 1 Milestone 5 tests: Unified Medication & Clinical Intervention Rule Engine.

Verifies:
  * Allergy cross-reactivity across penicillin, cephalosporin, sulfonamide, and NSAID classes.
  * Pregnancy teratogenicity checks across ACEi, ARB, fluoroquinolone, tetracycline, statin, and warfarin.
  * Renal impairment nephrotoxicity checks and explicit renal dose-adjustment pass-through.
  * Scenario intervention preconditions (e.g. DKA IV fluid resuscitation required before fixed-rate IV insulin).
  * Elimination of hardcoded case_id allergy special-cases from hospital_workflows.py and agents.py (TD-02 / TD-09).
"""
from __future__ import annotations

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


# ------------------------------------------------------------------ pure rule engine tests

def test_allergy_cross_reactivity_across_penicillin_cephalosporin_sulfa_and_nsaid():
    pen_case = {"allergies": "Penicillin (rash)"}
    v_pen = clinical_rules.validate_medication_order(pen_case, None, "Co-Amoxiclav 1.2g IV")
    assert v_pen.allowed is False
    assert v_pen.code == clinical_rules.CODE_MEDICATION_CONTRAINDICATED
    assert any("penicillin" in f.lower() for f in v_pen.flags)

    # Non-penicillin cephalosporin is allowed when only penicillin allergy is documented
    v_safe = clinical_rules.validate_medication_order(pen_case, None, "Ceftriaxone 2g IV")
    assert v_safe.allowed is True

    ceph_case = {"allergies": "Cephalosporin (anaphylaxis)"}
    v_ceph = clinical_rules.validate_medication_order(ceph_case, None, "Ceftriaxone 2g IV")
    assert v_ceph.allowed is False
    assert any("cephalosporin" in f.lower() for f in v_ceph.flags)

    sulfa_case = {"allergies": "Sulfonamide (Stevens-Johnson rash)"}
    v_sulfa = clinical_rules.validate_medication_order(sulfa_case, None, "Co-trimoxazole 960mg PO")
    assert v_sulfa.allowed is False
    assert any("sulfonamide" in f.lower() for f in v_sulfa.flags)

    nsaid_case = {"allergies": "NSAID (bronchospasm)"}
    v_nsaid = clinical_rules.validate_medication_order(nsaid_case, None, "Ibuprofen 400mg PO")
    assert v_nsaid.allowed is False
    assert any("nsaid" in f.lower() for f in v_nsaid.flags)


def test_pregnancy_teratogenicity_blocks_acei_arb_fluoroquinolone_tetracycline_statin_warfarin():
    preg_case = {"sex": "pregnant woman, 32 weeks gestation", "allergies": "NKDA"}
    for drug in ("Enalapril 10mg", "Losartan 50mg", "Ciprofloxacin 500mg", "Doxycycline 100mg", "Atorvastatin 20mg", "Warfarin 5mg"):
        verdict = clinical_rules.validate_medication_order(preg_case, None, drug)
        assert verdict.allowed is False, f"{drug} should be blocked in pregnancy"
        assert any("teratogenic" in f.lower() for f in verdict.flags)

    # Labetalol is safe in pregnancy
    assert clinical_rules.validate_medication_order(preg_case, None, "Labetalol 20mg IV").allowed is True


def test_renal_impairment_nephrotoxicity_requires_explicit_renal_dose_adjustment():
    ckd_case = {"sex": "adult man", "comorbidities": ["ckd"], "facts": {"history": "Stage 3b chronic kidney disease"}}
    unadjusted = clinical_rules.validate_medication_order(ckd_case, None, "Gentamicin 5 mg/kg IV STAT")
    assert unadjusted.allowed is False
    assert any("nephrotoxicity" in f.lower() for f in unadjusted.flags)

    adjusted = clinical_rules.validate_medication_order(ckd_case, None, "Gentamicin 2 mg/kg IV renally adjusted for eGFR")
    assert adjusted.allowed is True


def test_intervention_preconditions_block_dka_insulin_before_fluids_and_allow_after_fluids():
    dka_scn = simulation.load_scenarios()["dka-001"]
    dka_case = main.CASES["dka-001"]

    before_fluids = clinical_rules.validate_intervention(dka_scn, dka_case, "insulin_infusion", done_interventions=())
    assert before_fluids.allowed is False
    assert before_fluids.code == clinical_rules.CODE_PRECONDITION_UNMET
    assert before_fluids.missing_preconditions == ("fluids",)
    assert "fluid resuscitation" in before_fluids.message.lower()

    after_fluids = clinical_rules.validate_intervention(dka_scn, dka_case, "insulin_infusion", done_interventions=("fluids",))
    assert after_fluids.allowed is True


def test_intervention_condition_contraindications_pregnancy_and_renal():
    scn = {
        "interventions": {
            "nsaid_bolus": {
                "label": "IV Ketorolac 30mg",
                "contraindicated_if": ["pregnancy", "renal_impairment"],
            }
        }
    }
    v_preg = clinical_rules.validate_intervention(scn, {"sex": "pregnant woman"}, "nsaid_bolus")
    assert v_preg.allowed is False
    assert v_preg.code == clinical_rules.CODE_CONTRAINDICATED_CONDITION
    assert v_preg.rule_id == "nsaid_bolus:contraindicated-pregnancy"

    v_renal = clinical_rules.validate_intervention(scn, {"sex": "adult man", "comorbidities": ["ckd"]}, "nsaid_bolus")
    assert v_renal.allowed is False
    assert v_renal.rule_id == "nsaid_bolus:contraindicated-renal"


def test_zero_hardcoded_case_id_penicillin_special_cases_remain_in_workflows_or_agents():
    """Verify TD-02 and TD-09 are resolved: no hardcoded case.get('id') == 'respiratory-severe-001' allergy checks."""
    hw_src = (BACKEND / "hospital_workflows.py").read_text(encoding="utf-8")
    ag_src = (BACKEND / "agents.py").read_text(encoding="utf-8")
    assert 'case.get("id") == "respiratory-severe-001"' not in hw_src
    assert 'case.get("id") == "respiratory-severe-001"' not in ag_src


# ------------------------------------------------------------------ HTTP API integration test

PW = "secure-hospital-password-123"


def test_http_dka_bedside_insulin_refused_before_fluids_and_allowed_after_fluids(tmp_path, monkeypatch):
    db_path = tmp_path / "unified-rules.db"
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
            ("inst-u", "Unified Rules Hospital", main.now()),
        )
        stu_uid = create_user(
            db, email="stu-u@hospital.example.edu", display_name="Student U",
            password=PW, role="medical_student", institution_id="inst-u",
        )
        stu_hdr = {"Authorization": f"Bearer {issue_session(db, stu_uid)}"}
        db.commit()

    with TestClient(main.app) as client:
        s_res = client.post("/api/sessions", headers=stu_hdr, json={"learner": "Student U", "case_id": "dka-001", "mode": "practice"})
        assert s_res.status_code == 200
        sid = s_res.json()["session_id"]

        # 1. Attempting insulin_infusion before fluids is refused with HTTP 409 and audited in encounter_events
        r_early = client.post(f"/api/sessions/{sid}/intervene", headers=stu_hdr, json={"action": "insulin_infusion"})
        assert r_early.status_code == 409, r_early.text
        assert "fluid resuscitation" in r_early.json()["detail"].lower()

        ev_ledger = client.get(f"/api/sessions/{sid}/events", headers=stu_hdr).json()
        assert ev_ledger["verification"]["valid"] is True
        rejected = [e for e in ev_ledger["events"] if e["event_type"] == "sim_intervene_rejected"]
        assert len(rejected) == 1
        assert rejected[0]["payload"]["code"] == clinical_rules.CODE_PRECONDITION_UNMET
        assert rejected[0]["payload"]["missing_preconditions"] == ["fluids"]

        # 2. Administer IV fluids first
        r_fluids = client.post(f"/api/sessions/{sid}/intervene", headers=stu_hdr, json={"action": "fluids"})
        assert r_fluids.status_code == 200, r_fluids.text

        # 3. Now insulin_infusion precondition is satisfied and succeeds
        r_ins = client.post(f"/api/sessions/{sid}/intervene", headers=stu_hdr, json={"action": "insulin_infusion"})
        assert r_ins.status_code == 200, r_ins.text
        st_after = client.get(f"/api/sessions/{sid}/state", headers=stu_hdr).json()
        assert "fluids" in st_after["done_interventions"]
        assert "insulin_infusion" in st_after["done_interventions"]
