"""Comprehensive tests for Case Factory 2.0 (Objectives 3, 4, 5, 6, 7, 8, 9).

Verifies:
  - Canonical package separation (Blueprint, PatientVariant, SimulationScenario, AssessmentBlueprint, EvidenceBundle, GeneratedCaseInstance)
  - 100% deterministic reproducibility, SHA-256 content hashes, generation audit ledger & cryptographic replay
  - 17-dimension Medical Linter v2.0.0 structured findings & non-clinical-validity disclaimer
  - Meaningful clinical variation & explicit compatibility constraint rejection
  - Strict governance: Draft-only entry, auto_approve bypass blocked, institutional family-envelope vs individual review
  - Duplicate detection, side-by-side comparison, reviewer assignment, source provenance, and truthful coverage analytics
"""
from __future__ import annotations

import copy
import sqlite3
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))

import auth_routes  # noqa: E402
import case_lifecycle  # noqa: E402
import main  # noqa: E402
import simulation  # noqa: E402
from generator import factory, medical_linter, variation  # noqa: E402
from identity import create_user, init_identity_schema, issue_session  # noqa: E402

PW = "secure-case-factory-pass-2026"


# ------------------------------------------------------------------ Objective 3 & 4: Package & Reproducibility

def test_canonical_package_always_includes_paired_simulation_scenario_and_is_playable():
    inst = factory.generate_case_package(
        archetype_id="neonatal_sepsis",
        phenotype="south-asian-female",
        age=0.04,
        age_group="neonate",
        severity="severe",
        presentation_variant="classic",
        complications=["hypoglycaemia"],
        resource_setting="district_hospital",
        seed="neo-repro-seed-01",
    )
    assert inst.lifecycle_status == "draft"
    assert inst.patient_variant.age_group == "neonate"
    assert inst.patient_variant.fitzpatrick_type == "IV"
    assert inst.simulation_scenario.case_id == inst.case_id
    assert inst.simulation_scenario.baseline["hr"] > 120
    assert "dextrose_bolus" in inst.simulation_scenario.interventions
    assert len(inst.simulation_scenario.branches) >= 4
    assert sum(d.max_points for d in inst.assessment_blueprint.domains) == 100
    assert len(inst.evidence_bundle.source_references) >= 1
    assert inst.validation_report.passed is True
    assert "NOT proof of clinical validity" in inst.validation_report.clinical_validity_disclaimer

    # Paired SimulationScenario works directly with the physiological runtime engine
    scn = inst.simulation_scenario.model_dump()
    st = simulation.replay(scn, [{"type": "sim_intervene", "key": "oxygen"}, {"type": "sim_intervene", "key": "escalate"}])
    cur = simulation.current_state(scn, st)
    assert cur["vitals"]["spo2"] >= scn["baseline"]["spo2"]
    ex = simulation.examine(scn, st, "inspect:wristband")
    assert inst.patient_variant.patient_name.upper() in ex["finding"]


def test_deterministic_reproducibility_same_seed_same_hashes():
    kwargs = dict(
        archetype_id="sepsis",
        phenotype="hispanic-female",
        age=46,
        comorbidities=["diabetes", "ckd"],
        allergy="penicillin",
        severity="critical",
        presentation_variant="late_presentation",
        complications=["acute_kidney_injury"],
        treatment_response="partial_responder",
        progression_profile="rapid_deterioration",
        resource_setting="rural_clinic",
        seed="deterministic-seed-42",
    )
    inst_a = factory.generate_case_package(**kwargs)
    inst_b = factory.generate_case_package(**kwargs)

    assert inst_a.case_id == inst_b.case_id
    assert inst_a.generation_metadata.case_content_hash == inst_b.generation_metadata.case_content_hash
    assert inst_a.generation_metadata.scenario_content_hash == inst_b.generation_metadata.scenario_content_hash
    assert inst_a.generation_metadata.package_content_hash == inst_b.generation_metadata.package_content_hash
    assert inst_a.patient_variant.patient_name == inst_b.patient_variant.patient_name

    inst_diff = factory.generate_case_package(**{**kwargs, "seed": "deterministic-seed-99"})
    assert inst_diff.case_id != inst_a.case_id
    assert inst_diff.generation_metadata.package_content_hash != inst_a.generation_metadata.package_content_hash


# ------------------------------------------------------------------ Objective 6: Variation & Compatibility Constraints

def test_variation_compatibility_constraints_reject_impossible_combinations():
    archs = factory.load_archetypes()
    assert len(archs) >= 10
    assert len(variation.DEMOGRAPHIC_PROFILES) >= 12
    assert len(variation.COMORBIDITY_SPECS) >= 12

    # 1. Pregnant male rejected
    with pytest.raises(ValueError, match="COMPAT-PREG-002"):
        factory.generate_case_package(
            archetype_id="sepsis", phenotype="black-male", age=30, pregnancy_status="third_trimester"
        )

    # 2. Pre-eclampsia at 10 weeks gestation rejected
    with pytest.raises(ValueError, match="COMPAT-PREG-010"):
        factory.generate_case_package(
            archetype_id="obstetric_emergency", phenotype="white-female", age=28,
            pregnancy_status="first_trimester", gestational_weeks=10,
        )

    # 3. Pediatric COPD in 4-year-old rejected
    with pytest.raises(ValueError, match="COMPAT-COMORB-002"):
        factory.generate_case_package(
            archetype_id="pediatric_febrile_illness", phenotype="east-asian-male", age=4, comorbidities=["copd"]
        )

    # 4. Mutually incompatible Type 1 + Type 2 diabetes rejected
    with pytest.raises(ValueError, match="COMPAT-COMORB-005"):
        factory.generate_case_package(
            archetype_id="sepsis", phenotype="white-male", age=45, comorbidities=["type1_diabetes", "type2_diabetes"]
        )

    # 5. Male patient in obstetric emergency rejected
    with pytest.raises(ValueError, match="COMPAT-ARCH-SEX-001"):
        factory.generate_case_package(
            archetype_id="obstetric_emergency", phenotype="black-male", age=30
        )

    # 6. Incompatible complication (HELLP syndrome in acute stroke) rejected
    with pytest.raises(ValueError, match="COMPAT-COMP-002"):
        factory.generate_case_package(
            archetype_id="acute_stroke", phenotype="middle-eastern-male", age=68, complications=["hellp_syndrome"]
        )

    # 7. Masked elderly presentation in a 22-year-old rejected
    with pytest.raises(ValueError, match="COMPAT-PRES-002"):
        factory.generate_case_package(
            archetype_id="sepsis", phenotype="black-female", age=22, presentation_variant="masked_elderly"
        )


# ------------------------------------------------------------------ Objective 5: 17-Dimension Medical Linter v2.0.0

def test_medical_linter_v2_catches_clinical_physiological_and_scenario_defects():
    base = factory.generate_case_package(
        archetype_id="sepsis", phenotype="black-female", age=30,
        pregnancy_status="third_trimester", gestational_weeks=32,
        comorbidities=["ckd"], allergy="penicillin", seed="lint-test-1",
    )
    case = copy.deepcopy(base.case)
    scn = copy.deepcopy(base.simulation_scenario.model_dump())
    assess = copy.deepcopy(base.assessment_blueprint.model_dump())
    evid = copy.deepcopy(base.evidence_bundle.model_dump())

    # Inject multiple distinct violations across linter categories
    case["expected_actions"].append("Administer IV amoxicillin 1g and oral enalapril 10mg with gentamicin")
    case["facts"]["exam"] = "Patient is completely afebrile and comfortable."
    case["investigations"]["renal-electrolytes"]["result"] = "Sodium 195 mmol/L; Potassium 9.4 mmol/L; Chloride 100 mmol/L; HCO3 14 mmol/L; Glucose 72 mmol/L; Urea 12 mmol/L; Anion gap 12 mmol/L."
    scn["baseline"]["hr"] = 55  # contradicts case vitals
    scn["deterioration"][1]["at_minute"] = 2  # non-monotonic timing (< stage 1)
    scn["interventions"]["a_loop"] = {"label": "A", "required_prior_interventions": ["b_loop"]}
    scn["interventions"]["b_loop"] = {"label": "B", "required_prior_interventions": ["a_loop"]}
    scn["rules"].append({"id": "dangling-rule", "type": "action_missing", "action": "nonexistent_drug", "text": "Broken rule"})
    assess["domains"][0]["max_points"] = 5  # sum != 100

    rep = medical_linter.lint_case_package(case, scenario=scn, assessment=assess, evidence=evid, strict_package=True)
    assert rep["passed"] is False
    rule_ids = {f["rule_id"] for f in rep["findings"]}
    assert "ML-ALLERGY-001" in rule_ids
    assert "ML-PREG-MED-001" in rule_ids
    assert "ML-RENAL-001" in rule_ids
    assert "ML-EXAM-001" in rule_ids
    assert "ML-ELEC-001" in rule_ids
    assert "ML-ABG-003" in rule_ids or "ML-ABG-004" in rule_ids
    assert "ML-ELEC-002" in rule_ids
    assert "ML-TRAJ-001" in rule_ids
    assert "ML-TRAJ-002" in rule_ids
    assert "ML-INTV-003" in rule_ids
    assert "ML-BRANCH-002" in rule_ids
    assert "ML-RUBRIC-004" in rule_ids

    # Missing scenario is flagged in strict_package mode
    rep_no_scn = medical_linter.lint_case_package(base.case, scenario=None, strict_package=True)
    assert rep_no_scn["passed"] is False
    assert any(f["rule_id"] == "ML-SCHEMA-002" for f in rep_no_scn["findings"])


def test_batch_generation_across_all_10_archetypes_is_deduplicated_and_draft_only():
    archs = factory.load_archetypes()
    batch = factory.generate_batch_candidates(
        archetype_ids=sorted(archs.keys()),
        count=30,
        base_seed="scale-check-2026",
        archetypes=archs,
    )
    assert batch["generated_count"] == 30
    assert batch["validated_count"] == 30
    assert all(c.lifecycle_status == "draft" for c in batch["candidates"])
    assert len({c.case_id for c in batch["candidates"]}) == 30
    assert len({c.generation_metadata.clinical_fingerprint for c in batch["candidates"]}) == 30


# ------------------------------------------------------------------ Objective 7 & 8: HTTP Governance & Faculty Workspace APIs

@pytest.fixture()
def cf2_api(tmp_path, monkeypatch):
    db_path = tmp_path / "cf2-governance.db"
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
            ("inst-cf2", "Case Factory 2.0 Medical School", main.now()),
        )
        ed1_uid = create_user(
            db, email="ed1@cf2.edu", display_name="Dr. Author One",
            password=PW, role="educator", institution_id="inst-cf2",
        )
        sup_uid = create_user(
            db, email="sup1@cf2.edu", display_name="Prof. Governance Chair",
            password=PW, role="clinical_supervisor", institution_id="inst-cf2",
        )
        stu_uid = create_user(
            db, email="stu1@cf2.edu", display_name="Learner CF2",
            password=PW, role="medical_student", institution_id="inst-cf2",
        )
        hdrs = {
            "author": {"Authorization": f"Bearer {issue_session(db, ed1_uid)}"},
            "supervisor": {"Authorization": f"Bearer {issue_session(db, sup_uid)}"},
            "student": {"Authorization": f"Bearer {issue_session(db, stu_uid)}"},
            "author_uid": ed1_uid,
            "supervisor_uid": sup_uid,
        }
        db.commit()
    with TestClient(main.app) as client:
        yield client, hdrs


def test_direct_auto_approve_bypass_is_blocked_and_generated_cases_enter_draft(cf2_api):
    client, hdrs = cf2_api

    # Direct auto_approve bypass on legacy /api/educator/generate-scenario must return 403
    blocked = client.post(
        "/api/educator/generate-scenario",
        headers=hdrs["author"],
        json={"archetype_id": "sepsis", "phenotype": "black-male", "auto_approve": True},
    )
    assert blocked.status_code == 403
    assert "disabled" in blocked.json()["detail"].lower()

    # Normal call generates a Draft candidate with paired SimulationScenario
    ok = client.post(
        "/api/educator/generate-scenario",
        headers=hdrs["author"],
        json={"archetype_id": "sepsis", "phenotype": "black-male", "age": 55, "comorbidities": ["diabetes"]},
    )
    assert ok.status_code == 200, ok.text
    body = ok.json()
    assert body["lifecycle_status"] == "draft"
    assert body["simulation_scenario"]["case_id"] == body["case_id"]
    assert body["validation_report"]["passed"] is True

    # Draft candidate must NOT appear in learner's /api/cases catalog
    learner_cases = [c["id"] for c in client.get("/api/cases", headers=hdrs["student"]).json()["cases"]]
    assert body["case_id"] not in learner_cases


def test_full_cf2_workflow_family_envelope_vs_individual_review_replay_compare_duplicates_and_analytics(cf2_api):
    client, hdrs = cf2_api

    # 1. Catalog discovery
    cat = client.get("/api/case-factory/catalog", headers=hdrs["author"])
    assert cat.status_code == 200, cat.text
    cat_data = cat.json()
    assert cat_data["generator_version"] == "2.0.0"
    assert len(cat_data["archetypes"]) >= 10

    # 2. Institution approves an archetype family envelope for 'sepsis' (only moderate/severe, emergency_department, diabetes/ckd)
    fam_res = client.post(
        "/api/case-factory/families/approve",
        headers=hdrs["supervisor"],
        json={
            "archetype_id": "sepsis",
            "archetype_version": "2.0.0",
            "permitted_envelope": {
                "allowed_age_groups": ["young_adult", "middle_adult"],
                "min_age_years": 20,
                "max_age_years": 64,
                "allowed_sexes": ["male", "female"],
                "pregnancy_allowed": False,
                "allowed_pregnancy_statuses": ["not_pregnant"],
                "allowed_comorbidities": ["diabetes", "ckd"],
                "allowed_severities": ["moderate", "severe"],
                "allowed_presentations": ["classic"],
                "allowed_complications": ["acute_kidney_injury"],
                "allowed_resource_settings": ["emergency_department"],
            },
            "approver_qualification": "FRCEM Consultant Intensivist",
            "approval_notes": "Approved sepsis archetype envelope for adult ED moderate-to-severe presentations.",
            "review_expiry_date": "2027-12-31",
        },
    )
    assert fam_res.status_code == 200, fam_res.text
    assert fam_res.json()["status"] == "active"

    # 3. Generate Variant A strictly INSIDE approved envelope
    gen_in = client.post(
        "/api/case-factory/generate",
        headers=hdrs["author"],
        json={
            "archetype_id": "sepsis",
            "phenotype": "south-asian-male",
            "age": 48,
            "comorbidities": ["diabetes"],
            "severity": "severe",
            "presentation_variant": "classic",
            "resource_setting": "emergency_department",
            "seed": "env-inside-01",
        },
    )
    assert gen_in.status_code == 200, gen_in.text
    in_data = gen_in.json()
    assert in_data["lifecycle_status"] == "draft"
    assert in_data["instance"]["generation_metadata"]["within_approved_envelope"] is True
    case_in_id = in_data["instance"]["case_id"]
    op_in_id = in_data["generation_id"]

    # Cryptographic Replay check
    rep_res = client.post(f"/api/case-factory/operations/{op_in_id}/replay", headers=hdrs["author"])
    assert rep_res.status_code == 200, rep_res.text
    assert rep_res.json()["verified_identical"] is True

    # Family-level approval succeeds for Variant A -> Approved -> Published
    fam_app = client.post(
        f"/api/case-factory/cases/{case_in_id}/family-approve",
        headers=hdrs["supervisor"],
        json={"approval_notes": "Within institutional sepsis family envelope."},
    )
    assert fam_app.status_code == 200, fam_app.text
    assert fam_app.json()["lifecycle_status"] == "approved"
    assert fam_app.json()["approval_pathway"] == "family_approved"

    pub_in = client.post(
        f"/api/educator/lifecycle/cases/{case_in_id}/publish",
        headers=hdrs["supervisor"],
        json={"publication_notes": "Published via approved family envelope"},
    )
    assert pub_in.status_code == 200, pub_in.text
    assert pub_in.json()["lifecycle_status"] == "published"

    # Learner can start a live session on published Case Factory 2.0 case and run its paired SimulationScenario!
    sess = client.post(
        "/api/sessions",
        headers=hdrs["student"],
        json={"learner": "Learner CF2", "case_id": case_in_id, "mode": "practice"},
    )
    assert sess.status_code == 200, sess.text
    sid = sess.json()["session_id"]
    st_res = client.get(f"/api/sessions/{sid}/state", headers=hdrs["student"])
    assert st_res.status_code == 200 and st_res.json()["simulated"] is True

    # 4. Generate Variant B OUTSIDE approved envelope (pregnant + rural_clinic + critical)
    gen_out = client.post(
        "/api/case-factory/generate",
        headers=hdrs["author"],
        json={
            "archetype_id": "sepsis",
            "phenotype": "black-female",
            "age": 29,
            "pregnancy_status": "third_trimester",
            "gestational_weeks": 31,
            "severity": "critical",
            "resource_setting": "rural_clinic",
            "seed": "env-outside-01",
        },
    )
    assert gen_out.status_code == 200, gen_out.text
    out_data = gen_out.json()
    assert out_data["instance"]["generation_metadata"]["within_approved_envelope"] is False
    case_out_id = out_data["instance"]["case_id"]

    # Family approval MUST BE BLOCKED for Variant B!
    fam_blocked = client.post(
        f"/api/case-factory/cases/{case_out_id}/family-approve",
        headers=hdrs["supervisor"],
        json={"approval_notes": "Should fail because outside envelope"},
    )
    assert fam_blocked.status_code == 422
    assert "outside" in fam_blocked.json()["detail"].lower()

    # Assign reviewer (cannot assign author -> 403; assign supervisor -> 200)
    self_assign = client.post(
        f"/api/case-factory/cases/{case_out_id}/assign-reviewer",
        headers=hdrs["author"],
        json={"reviewer_user_id": hdrs["author_uid"], "reviewer_name": "Dr. Author One"},
    )
    assert self_assign.status_code == 403
    ok_assign = client.post(
        f"/api/case-factory/cases/{case_out_id}/assign-reviewer",
        headers=hdrs["author"],
        json={"reviewer_user_id": hdrs["supervisor_uid"], "reviewer_name": "Prof. Governance Chair"},
    )
    assert ok_assign.status_code == 200
    assert ok_assign.json()["assigned_reviewer"]["user_id"] == hdrs["supervisor_uid"]

    # Individual clinical review pathway succeeds for Variant B
    assert client.post(f"/api/educator/lifecycle/cases/{case_out_id}/submit-review", headers=hdrs["author"], json={"submission_notes": "Ready"}).status_code == 200
    ind_rev = client.post(
        f"/api/educator/lifecycle/cases/{case_out_id}/clinical-review",
        headers=hdrs["supervisor"],
        json={
            "decision": "approve",
            "reviewer_qualification": "FRCOG / Critical Care",
            "review_notes": "Individually reviewed maternal septic shock in rural clinic setting.",
        },
    )
    assert ind_rev.status_code == 200
    assert ind_rev.json()["approval_pathway"] == "individually_reviewed"

    # 5. Side-by-side comparison, batch candidate generation, duplicate scan, and truthful analytics
    cmp_res = client.post(
        "/api/case-factory/compare",
        headers=hdrs["author"],
        json={"left_case_id": case_in_id, "right_case_id": case_out_id},
    )
    assert cmp_res.status_code == 200
    assert cmp_res.json()["exact_match"] is False
    assert cmp_res.json()["difference_count"] >= 4

    batch_res = client.post(
        "/api/case-factory/generate-batch",
        headers=hdrs["author"],
        json={"archetype_ids": ["sepsis", "acute_stroke", "neonatal_sepsis"], "count": 6, "base_seed": "ui-batch-01"},
    )
    assert batch_res.status_code == 200, batch_res.text
    assert batch_res.json()["generated_count"] == 6
    assert all(c["lifecycle_status"] == "draft" for c in batch_res.json()["candidates"])

    dup_res = client.get("/api/case-factory/duplicates", headers=hdrs["author"])
    assert dup_res.status_code == 200
    assert dup_res.json()["total_scanned"] >= 8

    analytics_res = client.get("/api/case-factory/analytics", headers=hdrs["author"])
    assert analytics_res.status_code == 200
    m = analytics_res.json()["metrics"]
    assert m["generated_candidates"] == 8
    assert m["automatically_validated_variants"] == 8
    assert m["family_approved_variants"] == 1
    assert m["individually_clinically_reviewed_cases"] == 1
    assert m["published_institutional_cases"] == 1
    assert "NOT clinically validated" in analytics_res.json()["reporting_notice"]
