"""Case Factory 2.0 — Reproducible Clinical Case & Simulation Package Generator (Objectives 3, 4, 6).

Guarantees:
  - Every generated case is a complete canonical package (`GeneratedCaseInstance`) containing:
      * ClinicalCaseBlueprint summary
      * PatientVariant
      * SimulationScenario (1:1 physiological & physical-exam configuration — NEVER omitted)
      * AssessmentBlueprint (weighted 100-pt rubric + safety rules)
      * EvidenceBundle (guideline & source provenance)
      * GenerationMetadata (seed, versions, SHA-256 content hashes, clinical fingerprint)
      * ValidationReport (17-dimension medical linter v2.0.0 report + non-validity disclaimer)
  - 100% deterministic reproducibility: identical (archetype_id, archetype_version, parameters,
    generator_version, ruleset_version, seed) reproduces identical IDs, payloads, and SHA-256 hashes.
  - Every generation operation is persisted to `case_generation_operations` for full audit & replay.
  - All generated candidates enter `draft` status ONLY (never auto-approved or auto-published).
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import random
import secrets
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import clinical_rules
from . import medical_linter
from .models import (
    AssessmentBlueprint,
    AssessmentDomain,
    ClinicalCaseBlueprint,
    EvidenceBundle,
    GeneratedCaseInstance,
    GenerationMetadata,
    PatientVariant,
    ScenarioBranch,
    SimulationScenario,
    SourceReference,
    StructuredAllergy,
    ValidationFinding,
    ValidationReport,
    VariationEnvelope,
)
from .variation import (
    AGE_GROUP_SPECS,
    ALLERGY_PROFILES,
    COMORBIDITY_SPECS,
    COMPLICATION_SPECS,
    DEMOGRAPHIC_PROFILES,
    PRESENTATION_MODIFIERS,
    PROGRESSION_TIMING_SCALES,
    RESOURCE_SETTING_SPECS,
    SEVERITY_MODIFIERS,
    TREATMENT_RESPONSE_SCALES,
    check_envelope_membership,
    estimate_weight_kg,
    format_age_display,
    infer_age_group,
    validate_variant_compatibility,
)

GENERATOR_VERSION = "2.0.0"
ARCHETYPES_DIR = Path(__file__).resolve().parent / "archetypes"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256_digest(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def init_case_factory_schema(db: sqlite3.Connection) -> None:
    """Create persistent tables for generation audit records, custom blueprints, and paired simulation scenarios."""
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS case_generation_operations (
            generation_id TEXT PRIMARY KEY,
            institution_id TEXT NOT NULL,
            actor_user_id TEXT NOT NULL,
            actor_name TEXT NOT NULL,
            batch_id TEXT,
            source_mode TEXT NOT NULL DEFAULT 'procedural_factory_v2',
            archetype_id TEXT NOT NULL,
            archetype_version TEXT NOT NULL,
            generator_version TEXT NOT NULL,
            ruleset_version TEXT NOT NULL,
            linter_version TEXT NOT NULL,
            seed TEXT NOT NULL,
            input_parameters_json TEXT NOT NULL,
            input_parameters_hash TEXT NOT NULL,
            case_id TEXT,
            case_content_hash TEXT,
            scenario_content_hash TEXT,
            package_content_hash TEXT,
            clinical_fingerprint TEXT,
            linter_passed INTEGER NOT NULL DEFAULT 0,
            error_count INTEGER NOT NULL DEFAULT 0,
            warning_count INTEGER NOT NULL DEFAULT 0,
            within_approved_envelope INTEGER NOT NULL DEFAULT 0,
            approved_family_id TEXT,
            status TEXT NOT NULL,
            failure_reason TEXT,
            validation_report_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_case_gen_ops_inst
            ON case_generation_operations(institution_id, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_case_gen_ops_hash
            ON case_generation_operations(institution_id, package_content_hash);
        CREATE INDEX IF NOT EXISTS idx_case_gen_ops_fingerprint
            ON case_generation_operations(institution_id, clinical_fingerprint);

        CREATE TABLE IF NOT EXISTS case_scenarios (
            case_id TEXT NOT NULL,
            institution_id TEXT NOT NULL,
            version TEXT NOT NULL DEFAULT '0.1.0-draft',
            scenario_json TEXT NOT NULL,
            content_hash TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (case_id, institution_id)
        );

        CREATE TABLE IF NOT EXISTS custom_blueprints (
            blueprint_id TEXT NOT NULL,
            institution_id TEXT NOT NULL,
            archetype_id TEXT NOT NULL,
            archetype_version TEXT NOT NULL DEFAULT '2.0.0',
            title TEXT NOT NULL,
            specialty TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            content_hash TEXT NOT NULL,
            author_user_id TEXT NOT NULL,
            author_name TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (blueprint_id, institution_id)
        );
        """
    )


def load_archetypes(
    directory: Path = ARCHETYPES_DIR,
    *,
    db: sqlite3.Connection | None = None,
    institution_id: str | None = None,
) -> dict[str, dict[str, Any]]:
    """Load versioned built-in archetypes plus any institution-authored custom blueprints."""
    archetypes: dict[str, dict[str, Any]] = {}
    for p in sorted(directory.glob("*.json")):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            aid = data.get("archetype_id")
            if not aid:
                continue
            data.setdefault("archetype_version", "2.0.0")
            data.setdefault("blueprint_id", f"bp-{aid}")
            data.setdefault("source_origin", "builtin_archetype")
            archetypes[aid] = _ensure_archetype_defaults(data)
        except Exception:
            continue

    if db is not None and institution_id:
        init_case_factory_schema(db)
        rows = db.execute(
            "SELECT payload_json FROM custom_blueprints WHERE institution_id=? ORDER BY updated_at DESC",
            (institution_id,),
        ).fetchall()
        for row in rows:
            try:
                data = json.loads(row[0])
                aid = data.get("archetype_id")
                if aid:
                    data["source_origin"] = "institutional_blueprint"
                    archetypes[aid] = _ensure_archetype_defaults(data)
            except Exception:
                continue
    return archetypes


def _ensure_archetype_defaults(arch: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(arch)
    aid = str(out.get("archetype_id") or "custom")
    out.setdefault("archetype_version", "2.0.0")
    out.setdefault("blueprint_id", f"bp-{aid}")
    typical = out.get("typical_age_range") or [18, 80]
    min_a, max_a = float(typical[0]), float(typical[1])
    if "variation_envelope" not in out:
        if aid == "pediatric_febrile_illness":
            allowed_groups = ["infant", "toddler", "preschool", "school_age"]
            preg_ok = False
            allowed_sexes = ["male", "female"]
            allowed_comorbs = ["asthma", "sickle_cell_disease", "anaemia", "malnutrition", "hiv_immunosuppression", "type1_diabetes"]
            allowed_comps = ["hypoglycaemia", "respiratory_exhaustion", "febrile_seizure"]
        elif aid == "obstetric_emergency":
            allowed_groups = ["young_adult", "middle_adult"]
            preg_ok = True
            allowed_sexes = ["female"]
            allowed_comorbs = ["hypertension", "diabetes", "type2_diabetes", "anaemia", "ckd", "hiv_immunosuppression"]
            allowed_comps = ["hellp_syndrome", "pulmonary_oedema", "acute_kidney_injury", "coagulopathy"]
        else:
            allowed_groups = ["young_adult", "middle_adult", "older_adult", "geriatric"]
            preg_ok = aid not in ("neonatal_sepsis", "pediatric_febrile_illness")
            allowed_sexes = ["male", "female"]
            allowed_comorbs = [
                "diabetes", "type2_diabetes", "type1_diabetes", "ckd", "hypertension",
                "asthma", "copd", "heart_failure", "liver_cirrhosis",
                "hiv_immunosuppression", "sickle_cell_disease", "anaemia", "malnutrition",
            ]
            allowed_comps = [
                ck for ck, cs in COMPLICATION_SPECS.items() if aid in (cs.get("compatible_archetypes") or [])
            ]
        out["variation_envelope"] = {
            "allowed_age_groups": allowed_groups,
            "min_age_years": min_a,
            "max_age_years": max_a,
            "allowed_sexes": allowed_sexes,
            "pregnancy_allowed": preg_ok,
            "pregnancy_required": aid in ("obstetric_emergency", "postpartum_haemorrhage"),
            "allowed_pregnancy_statuses": (
                ["second_trimester", "third_trimester"] if aid == "obstetric_emergency"
                else (["postpartum"] if aid == "postpartum_haemorrhage" else (
                    ["not_pregnant", "first_trimester", "second_trimester", "third_trimester", "postpartum"] if preg_ok else ["not_pregnant"]
                ))
            ),
            "allowed_phenotypes": (
                [k for k, v in DEMOGRAPHIC_PROFILES.items() if v["biological_sex"] in allowed_sexes]
            ),
            "allowed_comorbidities": allowed_comorbs,
            "allowed_severities": ["mild", "moderate", "severe", "critical"],
            "allowed_presentations": ["classic", "atypical", "late_presentation", "masked_elderly", "decompensated"],
            "allowed_complications": allowed_comps,
            "allowed_treatment_responses": ["rapid_responder", "standard_responder", "partial_responder", "refractory"],
            "allowed_progressions": ["stable", "gradual_deterioration", "rapid_deterioration", "biphasic"],
            "allowed_resource_settings": list(RESOURCE_SETTING_SPECS.keys()),
        }
    if not out.get("learning_objectives"):
        out["learning_objectives"] = [
            f"Perform structured ABCDE assessment and stabilization for {out.get('title', aid)}",
            "Construct and prioritize a clinically coherent differential diagnosis",
            "Select and interpret indicated diagnostic investigations without delaying urgent stabilization",
            "Deliver safe, guideline-concordant treatment respecting comorbidities, pregnancy, renal function, and allergies",
        ]
    if not out.get("source_references"):
        out["source_references"] = [
            {
                "title": g,
                "authority": g.split(" ")[0],
                "year": "2023",
                "url": "",
                "identifier": f"GL-{aid.upper()}-{idx + 1}",
                "verification_status": "guideline_lead_requires_faculty_verification",
            }
            for idx, g in enumerate(out.get("guidelines") or ["WHO / National Standard Treatment Guidelines"])
        ]
    return out


def build_blueprint_model(archetype: dict[str, Any]) -> ClinicalCaseBlueprint:
    arch = _ensure_archetype_defaults(archetype)
    return ClinicalCaseBlueprint(
        blueprint_id=arch["blueprint_id"],
        archetype_id=arch["archetype_id"],
        archetype_version=str(arch.get("archetype_version", "2.0.0")),
        title=arch["title"],
        specialty=arch.get("specialty", "Internal Medicine"),
        subspecialty=arch.get("subspecialty", ""),
        pathophysiology=arch.get("pathophysiology", ""),
        learner_levels=arch.get("learner_levels", ["Clinical-year student", "Intern / FY1", "Resident / Registrar"]),
        learning_objectives=arch.get("learning_objectives", []),
        variation_envelope=VariationEnvelope(**(arch.get("variation_envelope") or {})),
        baseline_vitals_rules={k: float(v) for k, v in (arch.get("baseline_vitals_rules") or {}).items()},
        facts_template=dict(arch.get("facts") or {}),
        investigations_template=copy.deepcopy(arch.get("investigations_template") or {}),
        differential_pool=list(arch.get("expected_differentials") or []),
        expected_actions_template=list(arch.get("expected_actions") or []),
        critical_errors_template=list(arch.get("critical_errors") or []),
        simulation_template=dict(arch.get("simulation_template") or {}),
        guidelines=list(arch.get("guidelines") or []),
        source_references=list(arch.get("source_references") or []),
    )


def _clamp_vitals_for_age(
    vitals: dict[str, float],
    age_group: str,
    diagnosis: str,
) -> dict[str, float]:
    """Ensure modulated baseline vitals remain strictly within age-specific plausible physiological bounds."""
    spec = AGE_GROUP_SPECS[age_group]
    min_hr, max_hr = spec["hr_plausible"]
    min_rr, max_rr = spec["rr_plausible"]
    min_sbp, max_sbp = spec["sbp_plausible"]
    min_dbp, max_dbp = spec["dbp_plausible"]
    min_temp, max_temp = spec["temp_plausible"]
    min_pp = spec["min_pulse_pressure"]

    hr = int(round(max(min_hr + 4, min(max_hr - 6, vitals["hr"]))))
    rr = int(round(max(min_rr + 2, min(max_rr - 4, vitals["rr"]))))
    sbp = int(round(max(min_sbp + 4, min(max_sbp - 10, vitals["sbp"]))))
    dbp = int(round(max(min_dbp + 2, min(max_dbp - 6, vitals["dbp"]))))
    if sbp - dbp < min_pp:
        dbp = max(min_dbp, sbp - max(min_pp + 4, 20))
    if "shock" in diagnosis.lower():
        min_si = 0.95 if not spec["is_pediatric"] else 1.15
        if sbp > 0 and (hr / float(sbp)) < min_si:
            hr = min(max_hr - 4, int(math.ceil(sbp * (min_si + 0.08))))
    spo2 = int(round(max(78, min(100, vitals["spo2"]))))
    temp = round(max(min_temp + 0.2, min(max_temp - 0.3, vitals["temp"])), 1)
    return {"hr": hr, "rr": rr, "sbp": sbp, "dbp": dbp, "spo2": spo2, "temp": temp}


def _recompute_abg_for_severity(result_text: str, severity: str) -> str:
    """Adjust ABG text cleanly while preserving exact Henderson-Hasselbalch mathematical consistency."""
    import re
    ph_m = re.search(r"pH\s*[:=]?\s*(\d\.\d{2})", result_text, re.I)
    paco2_m = re.search(r"PaCO[2₂]\s*[:=]?\s*(\d{1,2}(?:\.\d)?)", result_text, re.I)
    hco3_m = re.search(r"HCO[3₃]⁻?\s*[:=]?\s*(\d{1,2}(?:\.\d)?)", result_text, re.I)
    if not (ph_m and paco2_m and hco3_m):
        return result_text
    paco2 = float(paco2_m.group(1))
    hco3 = float(hco3_m.group(1))
    if paco2 > 48.0:
        # Primary hypercapnic / respiratory acidosis: scale PaCO2 rather than distorting metabolic HCO3 compensation
        if severity == "mild":
            paco2 = round(max(44.0, paco2 - 10.0), 1)
        elif severity == "moderate":
            paco2 = round(max(46.0, paco2 - 5.0), 1)
        elif severity == "critical":
            paco2 = round(min(86.0, paco2 + 8.0), 1)
    elif hco3 < 21.0:
        # Primary metabolic acidosis: adjust HCO3 and keep PaCO2 aligned with Winter's respiratory compensation
        if severity == "mild":
            hco3 = round(min(22.0, hco3 + 3.0), 1)
            paco2 = round(max(18.0, min(42.0, 1.5 * hco3 + 8.0)), 1)
        elif severity == "moderate":
            hco3 = round(min(21.0, hco3 + 1.5), 1)
            paco2 = round(max(18.0, min(40.0, 1.5 * hco3 + 8.0)), 1)
        elif severity == "critical":
            hco3 = round(max(7.0, hco3 - 2.0), 1)
            paco2 = round(max(14.0, min(38.0, 1.5 * hco3 + 8.0)), 1)
    else:
        # Normal or respiratory alkalosis
        if severity == "critical":
            hco3 = round(max(16.0, hco3 - 2.0), 1)
    new_ph = round(6.1 + math.log10(hco3 / (0.0307 * paco2)), 2)
    out = re.sub(r"(pH\s*[:=]?\s*)\d\.\d{2}", rf"\g<1>{new_ph:.2f}", result_text, count=1, flags=re.I)
    out = re.sub(r"(PaCO[2₂]\s*[:=]?\s*)\d{1,2}(?:\.\d)?", rf"\g<1>{paco2:.1f}", out, count=1, flags=re.I)
    out = re.sub(r"(HCO[3₃]⁻?\s*[:=]?\s*)\d{1,2}(?:\.\d)?", rf"\g<1>{hco3:.1f}", out, count=1, flags=re.I)
    lact_m = re.search(r"(Lactate\s*[:=]?\s*)(\d{1,2}(?:\.\d)?)", out, re.I)
    if lact_m:
        scale = SEVERITY_MODIFIERS[severity]["lactate_scale"]
        new_lact = round(max(0.8, min(14.0, float(lact_m.group(2)) * scale)), 1)
        out = re.sub(r"(Lactate\s*[:=]?\s*)\d{1,2}(?:\.\d)?", rf"\g<1>{new_lact:.1f}", out, count=1, flags=re.I)
    return out


def _build_simulation_scenario(
    *,
    case_id: str,
    arch: dict[str, Any],
    variant: PatientVariant,
    baseline: dict[str, float],
    exam_text: str,
    appearance_text: str,
) -> SimulationScenario:
    """Synthesize a rich, 100% consistent SimulationScenario paired 1:1 with the generated case."""
    aid = arch["archetype_id"]
    sev_mod = SEVERITY_MODIFIERS[variant.severity]
    prog_scale = PROGRESSION_TIMING_SCALES[variant.progression_profile]
    resp_scale = TREATMENT_RESPONSE_SCALES[variant.treatment_response]
    spec = AGE_GROUP_SPECS[variant.age_group]
    min_pp = spec["min_pulse_pressure"]

    t1 = max(4, int(round(8 * sev_mod["deterioration_delay_factor"] * prog_scale)))
    t2 = max(t1 + 4, int(round(14 * sev_mod["deterioration_delay_factor"] * prog_scale)))

    sbp0, dbp0 = int(baseline["sbp"]), int(baseline["dbp"])
    hr0, rr0, spo20 = int(baseline["hr"]), int(baseline["rr"]), int(baseline["spo2"])
    temp0 = float(baseline["temp"])

    sbp1 = max(int(spec["sbp_plausible"][0]) + 4, sbp0 - 6)
    dbp1 = max(int(spec["dbp_plausible"][0]) + 2, min(sbp1 - min_pp, dbp0 - 4))
    sbp2 = max(int(spec["sbp_plausible"][0]) + 2, sbp0 - 12)
    dbp2 = max(int(spec["dbp_plausible"][0]) + 2, min(sbp2 - min_pp, dbp0 - 8))

    deterioration = [
        {
            "stage": 1,
            "at_minute": t1,
            "label": "deteriorating",
            "vitals": {
                "spo2": max(78, spo20 - 3),
                "rr": min(int(spec["rr_plausible"][1]) - 2, rr0 + 4),
                "hr": min(int(spec["hr_plausible"][1]) - 4, hr0 + 8),
                "sbp": sbp1,
                "dbp": dbp1,
            },
        },
        {
            "stage": 2,
            "at_minute": t2,
            "label": "critical",
            "vitals": {
                "spo2": max(73, spo20 - 7),
                "rr": min(int(spec["rr_plausible"][1]) - 1, rr0 + 7),
                "hr": min(int(spec["hr_plausible"][1]) - 2, hr0 + 14),
                "sbp": sbp2,
                "dbp": dbp2,
            },
        },
    ]

    # Interventions calibrated to archetype, response profile, allergies, pregnancy, renal status, age/weight
    is_peds = spec["is_pediatric"]
    fluid_label = (
        f"Administer weight-based IV 0.9% Sodium Chloride bolus ({int(round(10 * variant.weight_kg))} mL = 10 mL/kg)"
        if is_peds
        else ("Administer cautious 250 mL isotonic crystalloid aliquot (heart failure / pre-eclampsia precaution)"
              if ("heart_failure" in variant.comorbidities or aid == "obstetric_emergency")
              else "Administer IV 0.9% Sodium Chloride 500 mL crystalloid bolus")
    )
    sbp_gain = max(4, int(round(12 * resp_scale)))
    dbp_gain = max(2, int(round(7 * resp_scale)))
    hr_drop = -max(3, int(round(9 * resp_scale)))

    interventions: dict[str, dict[str, Any]] = {
        "oxygen": {
            "label": "Start titrated supplemental oxygen",
            "response_by_stage": {
                "0": {
                    "label": "improving" if resp_scale >= 0.65 else "partial response",
                    "vitals": {
                        "spo2": min(99, spo20 + max(2, int(round(5 * resp_scale)))),
                        "rr": max(int(spec["rr_normal"][0]), rr0 - max(2, int(round(4 * resp_scale)))),
                        "hr": max(int(spec["hr_normal"][0]), hr0 - max(3, int(round(8 * resp_scale)))),
                    },
                },
                "1": {
                    "label": "improving" if resp_scale >= 0.8 else "partial response",
                    "vitals": {
                        "spo2": min(97, spo20 + max(1, int(round(3 * resp_scale)))),
                        "rr": max(int(spec["rr_normal"][0]), rr0 - max(1, int(round(2 * resp_scale)))),
                        "hr": max(int(spec["hr_normal"][0]), hr0 - max(2, int(round(5 * resp_scale)))),
                    },
                },
                "2": {
                    "label": "partial response",
                    "vitals": {
                        "spo2": min(94, spo20),
                        "rr": rr0,
                        "hr": hr0,
                    },
                },
            },
        },
        "fluids": {
            "label": fluid_label,
            "response_by_stage": None,
            "effects": {"sbp_delta": sbp_gain, "dbp_delta": dbp_gain, "hr_delta": hr_drop},
        },
        "monitoring": {
            "label": "Apply continuous multiparameter bedside monitoring (ECG, NIBP, SpO2)",
            "response_by_stage": None,
        },
        "escalate": {
            "label": "Escalate urgently to Senior Clinician / Specialty Team",
            "response_by_stage": None,
        },
    }

    # Pathology-specific interventions with explicit prerequisites & allergy/contraindication rules
    if aid in ("sepsis", "pediatric_febrile_illness", "neonatal_sepsis", "bacterial_meningitis", "primary_care_uncomplicated_uti_pyelonephritis"):
        abx_label = (
            f"Administer weight-based empiric IV antimicrobials ({variant.weight_kg:.1f} kg protocol)"
            if is_peds
            else "Administer broad-spectrum empiric IV antimicrobials within 1 hour"
        )
        interventions["antibiotics"] = {
            "label": abx_label,
            "allergy_sensitive_classes": ["penicillin", "cephalosporin"],
            "unspecified_agent_policy": "block_if_allergic",
            "renal_dose_adjustment_required": "ckd" in variant.comorbidities,
            "response_by_stage": None,
            "effects": {"temp_delta": round(-0.6 * resp_scale, 1), "hr_delta": -max(2, int(round(5 * resp_scale)))},
        }
    if aid == "bacterial_meningitis":
        interventions["dexamethasone_iv"] = {
            "label": "Administer IV Dexamethasone 10 mg with or immediately before first antimicrobial dose",
            "response_by_stage": None,
            "effects": {"temp_delta": -0.3},
        }
    if aid == "diabetic_ketoacidosis":
        interventions["insulin_infusion"] = {
            "label": "Start fixed-rate IV Insulin infusion (0.1 units/kg/hr) after fluids and potassium check",
            "required_prior_interventions": ["fluids"],
            "precondition_error": "Order held: IV crystalloid fluid resuscitation must be started before fixed-rate IV insulin in DKA.",
            "response_by_stage": None,
            "effects": {"hr_delta": -max(4, int(round(8 * resp_scale))), "rr_delta": -max(2, int(round(5 * resp_scale)))},
        }
    if aid in ("acute_dyspnoea", "copd_acute_exacerbation"):
        interventions["bronchodilator"] = {
            "label": "Administer oxygen-driven/air-driven nebulized Salbutamol 5 mg + Ipratropium 0.5 mg",
            "response_by_stage": None,
            "effects": {"spo2_delta": max(2, int(round(4 * resp_scale))), "rr_delta": -max(2, int(round(6 * resp_scale)))},
        }
        interventions["steroids"] = {
            "label": "Administer early systemic corticosteroid (IV Hydrocortisone 100 mg or PO Prednisolone)",
            "response_by_stage": None,
            "effects": {"rr_delta": -2},
        }
    if aid == "copd_acute_exacerbation":
        interventions["niv_bipap"] = {
            "label": "Initiate Non-Invasive Ventilation (BiPAP) for acute hypercapnic respiratory acidosis",
            "response_by_stage": None,
            "effects": {"spo2_delta": 3, "rr_delta": -max(3, int(round(6 * resp_scale)))},
        }
    if aid == "acute_decompensated_heart_failure":
        interventions["iv_loop_diuretic_niv"] = {
            "label": "Sit upright, administer IV Furosemide 40–80 mg, and initiate CPAP/NIV for acute pulmonary oedema",
            "response_by_stage": None,
            "effects": {"spo2_delta": max(3, int(round(5 * resp_scale))), "rr_delta": -max(3, int(round(6 * resp_scale))), "sbp_delta": -8},
        }
    if aid == "pulmonary_embolism":
        interventions["anticoagulation_thrombolysis"] = {
            "label": "Initiate therapeutic anticoagulation (LMWH/UFH) and evaluate systemic thrombolysis for massive PE",
            "response_by_stage": None,
            "effects": {"spo2_delta": max(2, int(round(4 * resp_scale))), "hr_delta": -max(4, int(round(8 * resp_scale)))},
        }
    if aid == "severe_malaria":
        interventions["artesunate_iv"] = {
            "label": f"Administer IV Artesunate 2.4 mg/kg STAT ({round(2.4 * variant.weight_kg, 1)} mg) + check blood glucose",
            "response_by_stage": None,
            "effects": {"temp_delta": round(-0.7 * resp_scale, 1), "hr_delta": -max(3, int(round(6 * resp_scale)))},
        }
    if aid == "upper_gi_bleed":
        interventions["ppi_endoscopy_transfusion"] = {
            "label": "Activate GI Bleed resuscitation: group & crossmatch, restrictive blood transfusion, IV PPI, and urgent endoscopy",
            "response_by_stage": None,
            "effects": {"sbp_delta": max(6, int(round(12 * resp_scale))), "hr_delta": -max(5, int(round(10 * resp_scale)))},
        }
    if aid == "acute_kidney_injury_hyperkalaemia":
        interventions["calcium_gluconate_insulin"] = {
            "label": "Administer IV 10% Calcium Gluconate 10 mL (cardioprotection) + IV Insulin-Dextrose potassium shift",
            "response_by_stage": None,
            "effects": {"hr_delta": -max(4, int(round(8 * resp_scale)))},
        }
    if aid == "anaphylaxis":
        interventions["adrenaline_im"] = {
            "label": "Administer IM Adrenaline (Epinephrine) 0.5 mg (1:1000) into anterolateral thigh STAT",
            "response_by_stage": None,
            "effects": {"sbp_delta": max(10, int(round(18 * resp_scale))), "spo2_delta": max(3, int(round(6 * resp_scale))), "rr_delta": -max(3, int(round(6 * resp_scale)))},
        }
    if aid == "sickle_cell_acute_chest":
        interventions["analgesia_hydration_antibiotics"] = {
            "label": "Deliver opioid analgesia, cautious isotonic hydration, incentive spirometry, and empiric ACS antimicrobials",
            "response_by_stage": None,
            "effects": {"spo2_delta": max(2, int(round(4 * resp_scale))), "hr_delta": -max(4, int(round(8 * resp_scale)))},
        }
    if aid == "status_epilepticus":
        interventions["benzodiazepine_rescue"] = {
            "label": "Administer first-line IV Lorazepam 4 mg (or IM Midazolam 10 mg) and prepare second-line IV Levetiracetam",
            "response_by_stage": None,
            "effects": {"hr_delta": -max(6, int(round(12 * resp_scale))), "rr_delta": -3, "spo2_delta": 3},
        }
    if aid in ("acute_appendicitis", "bowel_obstruction"):
        interventions["surgical_consult_npo_ivf"] = {
            "label": "Keep NPO, start IV crystalloid hydration, analgesia/antiemetic, NG decompression if obstructed, and urgent General Surgery consult",
            "response_by_stage": None,
            "effects": {"hr_delta": -max(3, int(round(6 * resp_scale))), "sbp_delta": 6},
        }
    if aid == "major_thermal_burn":
        interventions["parkland_fluids_airway"] = {
            "label": "Assess inhalation injury/early airway protection and start Parkland-guided warmed Ringer's Lactate resuscitation",
            "response_by_stage": None,
            "effects": {"sbp_delta": max(6, int(round(12 * resp_scale))), "hr_delta": -max(4, int(round(8 * resp_scale)))},
        }
    if aid == "ectopic_pregnancy_ruptured":
        interventions["surgical_theatre_blood"] = {
            "label": "Activate Emergency Gynaecology Theatre + Major Haemorrhage Protocol + crossmatched blood resuscitation",
            "response_by_stage": None,
            "effects": {"sbp_delta": max(8, int(round(14 * resp_scale))), "hr_delta": -max(6, int(round(12 * resp_scale)))},
        }
    if aid == "pediatric_severe_dehydration":
        interventions["weight_based_rehydration"] = {
            "label": f"Administer weight-based paediatric isotonic IV rehydration ({int(round(20 * variant.weight_kg))} mL = 20 mL/kg bolus) and check glucose",
            "response_by_stage": None,
            "effects": {"sbp_delta": max(5, int(round(10 * resp_scale))), "hr_delta": -max(8, int(round(16 * resp_scale)))},
        }
    if aid == "pediatric_bronchiolitis":
        interventions["humidified_oxygen_suction"] = {
            "label": "Perform gentle nasal suctioning, start humidified high-flow oxygen, and support hydration (NG/IV)",
            "response_by_stage": None,
            "effects": {"spo2_delta": max(3, int(round(5 * resp_scale))), "rr_delta": -max(4, int(round(8 * resp_scale)))},
        }
    if aid == "pediatric_croup":
        interventions["dexamethasone_nebulized_adrenaline"] = {
            "label": f"Administer Oral/IM Dexamethasone ({round(0.15 * variant.weight_kg, 2)}–{round(0.6 * variant.weight_kg, 2)} mg) + nebulized Adrenaline for stridor at rest",
            "response_by_stage": None,
            "effects": {"spo2_delta": max(2, int(round(4 * resp_scale))), "rr_delta": -max(4, int(round(8 * resp_scale)))},
        }
    if aid in ("acute_suicidal_crisis", "acute_psychosis_agitation"):
        interventions["de_escalation_safety_plan"] = {
            "label": "Conduct trauma-informed verbal de-escalation, ensure ligature-free safe observation, and involve Crisis Psychiatry",
            "response_by_stage": None,
            "effects": {"hr_delta": -max(4, int(round(10 * resp_scale))), "rr_delta": -2},
        }
    if aid == "alcohol_withdrawal_delirium_tremens":
        interventions["thiamine_benzodiazepine"] = {
            "label": "Administer high-dose IV Thiamine BEFORE dextrose + symptom-triggered IV/PO Benzodiazepine (CIWA-Ar protocol)",
            "response_by_stage": None,
            "effects": {"hr_delta": -max(6, int(round(14 * resp_scale))), "sbp_delta": -10},
        }
    if aid == "primary_care_hypertensive_urgency":
        interventions["oral_antihypertensive_followup"] = {
            "label": "Screen for acute end-organ damage, initiate/titrate safe oral antihypertensive therapy, and arrange 24–72h follow-up",
            "response_by_stage": None,
            "effects": {"sbp_delta": -max(10, int(round(18 * resp_scale))), "dbp_delta": -max(6, int(round(10 * resp_scale)))},
        }
    if aid == "obstetric_emergency":
        interventions["antihypertensive_labetalol"] = {
            "label": "Administer pregnancy-safe IV Labetalol / Hydralazine to lower BP below 160/110 mmHg",
            "response_by_stage": None,
            "effects": {"sbp_delta": -max(12, int(round(22 * resp_scale))), "dbp_delta": -max(8, int(round(14 * resp_scale))), "hr_delta": -6},
        }
        interventions["magnesium_sulfate"] = {
            "label": "Administer IV Magnesium Sulfate 4 g loading dose + 1 g/hr infusion (eclampsia prophylaxis)",
            "response_by_stage": None,
            "effects": {"sbp_delta": -6},
        }
    if aid == "postpartum_haemorrhage":
        interventions["uterine_massage_oxytocin"] = {
            "label": "Perform immediate bimanual uterine massage and start IV Oxytocin infusion",
            "response_by_stage": None,
            "effects": {"sbp_delta": max(6, int(round(12 * resp_scale))), "hr_delta": -max(5, int(round(10 * resp_scale)))},
        }
        interventions["tranexamic_acid"] = {
            "label": "Administer IV Tranexamic Acid 1 g over 10 minutes (WOMAN trial protocol)",
            "response_by_stage": None,
            "effects": {"sbp_delta": 6, "hr_delta": -4},
        }
    if aid == "trauma_haemorrhagic_shock":
        interventions["tranexamic_acid"] = {
            "label": "Administer IV Tranexamic Acid 1 g + activate Major Haemorrhage Protocol",
            "response_by_stage": None,
            "effects": {"sbp_delta": max(6, int(round(10 * resp_scale))), "hr_delta": -6},
        }
    if aid == "acute_coronary_syndrome":
        interventions["antiplatelet"] = {
            "label": "Administer loading dose Aspirin 300 mg + P2Y12 inhibitor per ACS protocol",
            "allergy_sensitive_classes": ["nsaid"],
            "unspecified_agent_policy": "block_if_allergic",
            "response_by_stage": None,
            "effects": {"hr_delta": -4},
        }
        interventions["analgesia_nitrates"] = {
            "label": "Administer titrated sublingual GTN (if SBP > 100 mmHg) and IV analgesia",
            "response_by_stage": None,
            "effects": {"sbp_delta": -8, "hr_delta": -6},
        }
    if aid in ("neonatal_sepsis", "pediatric_febrile_illness", "severe_malaria", "pediatric_severe_dehydration") or "hypoglycaemia" in variant.complications:
        interventions["dextrose_bolus"] = {
            "label": f"Administer IV 10% Dextrose bolus ({int(round(2 * variant.weight_kg))} mL = 2 mL/kg) for hypoglycaemia",
            "response_by_stage": None,
            "effects": {"hr_delta": -4},
        }

    # Physical examination findings tailored to age, sex, pregnancy, phenotype, and pathology
    allergy_banner = (
        ", ".join(f"{a.substance.upper()} ({a.reaction or 'documented allergy'})" for a in variant.allergies)
        if variant.allergies
        else "NO KNOWN DRUG ALLERGIES (NKDA)"
    )
    ctg_finding = (
        f"Cardiotocography (CTG): Gestation {variant.gestational_weeks or 32} weeks; baseline fetal heart rate 144 bpm with reassuring variability."
        if variant.pregnancy_status not in ("not_pregnant", "postpartum")
        else f"Cardiotocography (CTG): Not applicable for {variant.sex_label}."
    )
    warmer_finding = (
        f"Neonatal Radiant Warmer: Active thermal servo-control maintaining skin temperature for {variant.age_display} ({variant.weight_kg} kg)."
        if spec["is_neonatal"]
        else "Neonatal Radiant Warmer: Standby mode (not applicable to this patient)."
    )

    findings = {
        "inspect:general": f"{appearance_text} {exam_text}",
        "inspect:respiratory_effort": f"Respiratory rate {rr0}/min, SpO2 {spo20}% on room air. {exam_text}",
        "inspect:wristband": f"Patient ID Band: {variant.patient_name.upper()} · {variant.age_display} · {variant.weight_kg} kg · Allergy Alert: {allergy_banner}.",
        "inspect:hands": f"Periphery: {variant.cyanosis_and_perfusion_sign}.",
        "auscultate:right_lower": exam_text,
        "auscultate:left_lower": exam_text,
        "auscultate:mitral": f"Cardiac auscultation: Heart rate {hr0}/min; regular dual S1/S2.",
        "palpate:radial": f"Pulse rate {hr0}/min; BP {sbp0}/{dbp0} mmHg.",
        "palpate:temperature": f"Core temperature {temp0:.1f} °C.",
        "palpate:pupils": "Pupils equal and reactive to light (PEARL).",
        "palpate:abdomen": exam_text,
        "test:crt": f"Capillary refill time {'3.8' if sbp0 < 95 else '2.2'} seconds.",
        "tool:ctg": ctg_finding,
        "tool:infant_warmer": warmer_finding,
        "tool:ultrasound": f"Bedside point-of-care ultrasound available in {RESOURCE_SETTING_SPECS[variant.resource_setting]['label']}.",
    }

    rules: list[dict[str, Any]] = [
        {
            "id": "no-escalation",
            "type": "action_missing",
            "action": "escalate",
            "text": "Senior clinical escalation was never requested for this patient.",
        },
        {
            "id": "no-monitoring",
            "type": "action_missing",
            "action": "monitoring",
            "text": "Continuous bedside physiological monitoring was not initiated.",
        },
    ]
    if spo20 <= 93:
        rules.append(
            {
                "id": "no-oxygen",
                "type": "action_missing",
                "action": "oxygen",
                "text": "Supplemental oxygen was not administered despite baseline hypoxaemia.",
            }
        )
    if "antibiotics" in interventions:
        rules.append(
            {
                "id": "no-antibiotics",
                "type": "action_missing",
                "action": "antibiotics",
                "text": "Empiric IV antimicrobials were not initiated for suspected severe infection/sepsis.",
            }
        )

    # Explicit reachable branch transitions
    primary_stabilizers = ["oxygen"] if spo20 <= 93 else ["fluids"]
    if "antibiotics" in interventions:
        primary_stabilizers.append("antibiotics")
    elif "antihypertensive_labetalol" in interventions:
        primary_stabilizers.append("antihypertensive_labetalol")
    elif "uterine_massage_oxytocin" in interventions:
        primary_stabilizers.append("uterine_massage_oxytocin")

    branches = [
        ScenarioBranch(
            branch_id="br-deteriorate-1",
            label="Unresuscitated progression to Stage 1 deterioration",
            trigger=f"clock >= {t1}m without primary stabilization",
            from_state="baseline",
            to_state="stage_1_deteriorating",
            required_interventions=[],
            reachable=True,
        ),
        ScenarioBranch(
            branch_id="br-deteriorate-2",
            label="Continued unresuscitated progression to Critical Stage 2",
            trigger=f"clock >= {t2}m without primary stabilization",
            from_state="stage_1_deteriorating",
            to_state="stage_2_critical",
            required_interventions=[],
            reachable=True,
        ),
        ScenarioBranch(
            branch_id="br-stabilize",
            label="Primary physiological stabilization",
            trigger="Guideline-directed primary intervention completed",
            from_state="baseline",
            to_state="stabilizing",
            required_interventions=primary_stabilizers,
            reachable=True,
        ),
        ScenarioBranch(
            branch_id="br-rescue",
            label="Rescue stabilization from deterioration",
            trigger="Delayed primary stabilization initiated after Stage 1",
            from_state="stage_1_deteriorating",
            to_state="stabilizing",
            required_interventions=primary_stabilizers,
            reachable=True,
        ),
        ScenarioBranch(
            branch_id="br-disposition",
            label="Safe disposition / senior handover",
            trigger="Stabilized and senior escalation completed",
            from_state="stabilizing",
            to_state="disposition_ready",
            required_interventions=["escalate"],
            reachable=True,
        ),
    ]

    return SimulationScenario(
        scenario_id=f"{case_id}-sim",
        case_id=case_id,
        patient={
            "allergies": [a.model_dump() for a in variant.allergies],
            "pregnant": variant.pregnancy_status not in ("not_pregnant", "postpartum"),
            "pregnancy_status": variant.pregnancy_status,
            "gestational_weeks": variant.gestational_weeks,
            "renal_impairment": "ckd" in variant.comorbidities,
            "egfr_ml_min": variant.egfr_ml_min,
            "age_years": variant.age_years,
            "age_group": variant.age_group,
            "weight_kg": variant.weight_kg,
        },
        baseline=baseline,
        deterioration=deterioration,
        interventions=interventions,
        findings=findings,
        rules=rules,
        branches=branches,
    )


def _clinical_fingerprint(
    archetype_id: str,
    variant: PatientVariant,
) -> str:
    """Normalized structural clinical fingerprint used for near-duplicate detection."""
    key_obj = {
        "archetype_id": archetype_id,
        "age_group": variant.age_group,
        "biological_sex": variant.biological_sex,
        "pregnancy_status": variant.pregnancy_status,
        "severity": variant.severity,
        "presentation_variant": variant.presentation_variant,
        "comorbidities": sorted(set(variant.comorbidities)),
        "allergies": sorted(a.substance for a in variant.allergies),
        "complications": sorted(set(variant.complications)),
        "resource_setting": variant.resource_setting,
        "treatment_response": variant.treatment_response,
        "progression_profile": variant.progression_profile,
    }
    return hashlib.sha256(canonical_json(key_obj).encode("utf-8")).hexdigest()[:24]


def generate_case_package(
    *,
    archetype_id: str,
    phenotype: str = "black-male",
    age: float | None = None,
    age_group: str | None = None,
    biological_sex: str | None = None,
    pregnancy_status: str = "not_pregnant",
    gestational_weeks: int | None = None,
    comorbidities: list[str] | None = None,
    allergy: str = "none",
    severity: str = "severe",
    presentation_variant: str = "classic",
    complications: list[str] | None = None,
    treatment_response: str = "standard_responder",
    progression_profile: str = "gradual_deterioration",
    resource_setting: str = "emergency_department",
    learner_level: str = "Clinical-year student",
    seed: str | None = None,
    archetypes: dict[str, dict[str, Any]] | None = None,
    approved_family: dict[str, Any] | None = None,
    raise_on_lint_error: bool = False,
) -> GeneratedCaseInstance:
    """Deterministically generate a complete Case Factory 2.0 package (ALWAYS entering Draft state)."""
    all_archs = archetypes if archetypes is not None else load_archetypes()
    if archetype_id not in all_archs:
        raise ValueError(f"Unknown archetype '{archetype_id}'. Available: {sorted(all_archs.keys())}")
    arch = _ensure_archetype_defaults(all_archs[archetype_id])
    blueprint = build_blueprint_model(arch)

    # Normalise pregnancy shorthand from legacy comorbidity=['pregnancy']
    comorbs_raw = [str(c).strip().lower() for c in (comorbidities or []) if str(c).strip()]
    eff_preg_status = pregnancy_status
    eff_gest_weeks = gestational_weeks
    if "pregnancy" in comorbs_raw and eff_preg_status == "not_pregnant":
        eff_preg_status = "third_trimester"
    if archetype_id == "obstetric_emergency" and eff_preg_status == "not_pregnant":
        eff_preg_status = "third_trimester"
    if archetype_id == "postpartum_haemorrhage" and eff_preg_status == "not_pregnant":
        eff_preg_status = "postpartum"
    if archetype_id == "ectopic_pregnancy_ruptured" and eff_preg_status == "not_pregnant":
        eff_preg_status = "first_trimester"
    if eff_preg_status in ("first_trimester", "second_trimester", "third_trimester") and eff_gest_weeks is None:
        if archetype_id == "ectopic_pregnancy_ruptured":
            eff_gest_weeks = 8
        else:
            eff_gest_weeks = {"first_trimester": 10, "second_trimester": 22, "third_trimester": 32}[eff_preg_status]
    if eff_preg_status == "postpartum":
        eff_gest_weeks = None

    comps_clean = [str(c).strip().lower() for c in (complications or []) if str(c).strip()]

    # Explicit clinical compatibility validation (Objective 6)
    violations = validate_variant_compatibility(
        arch,
        phenotype=phenotype,
        age_years=age,
        age_group=age_group,
        biological_sex=biological_sex,
        pregnancy_status=eff_preg_status,
        gestational_weeks=eff_gest_weeks,
        comorbidities=comorbs_raw,
        severity=severity,
        presentation_variant=presentation_variant,
        complications=comps_clean,
        resource_setting=resource_setting,
        allergy=allergy,
    )
    if violations:
        details = "; ".join(f"[{v.code}] {v.message}" for v in violations)
        raise ValueError(f"Clinically incompatible variant parameters rejected: {details}")

    # Deterministic PRNG from explicit seed + canonical input signature
    explicit_seed = str(seed).strip() if seed and str(seed).strip() else f"cf2-{secrets.token_hex(6)}"
    canonical_inputs = {
        "archetype_id": archetype_id,
        "archetype_version": blueprint.archetype_version,
        "phenotype": phenotype,
        "age": age,
        "age_group": age_group,
        "biological_sex": biological_sex,
        "pregnancy_status": eff_preg_status,
        "gestational_weeks": eff_gest_weeks,
        "comorbidities": sorted(set(comorbs_raw)),
        "allergy": allergy,
        "severity": severity,
        "presentation_variant": presentation_variant,
        "complications": sorted(set(comps_clean)),
        "treatment_response": treatment_response,
        "progression_profile": progression_profile,
        "resource_setting": resource_setting,
        "learner_level": learner_level,
        "seed": explicit_seed,
        "generator_version": GENERATOR_VERSION,
        "ruleset_version": clinical_rules.RULES_VERSION,
    }
    input_hash = sha256_digest(canonical_inputs)
    rng = random.Random(input_hash)

    pheno_info = DEMOGRAPHIC_PROFILES[phenotype]
    resolved_sex = biological_sex or pheno_info["biological_sex"]

    # Deterministic age resolution
    if age is not None:
        resolved_age = float(age)
        resolved_group = age_group or infer_age_group(resolved_age)
    elif age_group:
        resolved_group = age_group
        lo, hi = AGE_GROUP_SPECS[age_group]["age_range"]
        if age_group in ("neonate", "infant"):
            resolved_age = round(rng.uniform(lo, hi), 2)
        else:
            resolved_age = float(rng.randint(int(math.ceil(lo)), int(math.floor(hi))))
    else:
        lo_a, hi_a = arch.get("typical_age_range", [25, 70])
        if eff_preg_status != "not_pregnant":
            lo_a, hi_a = max(18, lo_a), min(42, hi_a)
        if hi_a < 1:
            resolved_age = max(0.01, round(rng.uniform(lo_a, hi_a), 2))
        else:
            lo_int = int(math.ceil(lo_a))
            hi_int = max(lo_int, int(math.floor(hi_a)))
            resolved_age = float(rng.randint(lo_int, hi_int))
        resolved_group = infer_age_group(resolved_age)

    age_display = format_age_display(resolved_age, resolved_group)
    weight_kg = estimate_weight_kg(resolved_age, resolved_group, resolved_sex)
    patient_name = rng.choice(pheno_info["names"])

    # Sex label calibrated to age & pregnancy context
    if resolved_group == "neonate":
        sex_label = f"newborn {'boy' if resolved_sex == 'male' else 'girl'} ({age_display}), accompanied by caregiver"
    elif resolved_group in ("infant", "toddler", "preschool", "school_age"):
        sex_label = f"child ({'boy' if resolved_sex == 'male' else 'girl'}, {age_display}), accompanied by caregiver"
    elif eff_preg_status == "postpartum":
        sex_label = "postpartum woman"
    elif eff_preg_status != "not_pregnant":
        sex_label = f"pregnant woman, {eff_gest_weeks} weeks gestation"
    else:
        sex_label = "adult man" if resolved_sex == "male" else "adult woman"

    # Allergies
    allergies_list: list[StructuredAllergy] = []
    if allergy != "none" and ALLERGY_PROFILES.get(allergy):
        ap = ALLERGY_PROFILES[allergy]
        allergies_list.append(
            StructuredAllergy(
                substance=ap["substance"],
                classes=list(ap["classes"]),
                reaction=ap["reaction"],
            )
        )

    # Appearance description calibrated to age, Fitzpatrick skin tone, pregnancy & severity
    if resolved_group in ("neonate", "infant", "toddler", "preschool", "school_age"):
        appearance_desc = (
            f"{age_display.capitalize()} ({pheno_info['fitzpatrick_type']} Fitzpatrick skin tone) "
            f"accompanied by caregiver, appearing unwell with {pheno_info['cyanosis_sign']}."
        )
    elif eff_preg_status == "postpartum":
        appearance_desc = (
            f"Postpartum {pheno_info['appearance_desc']} with {pheno_info['cyanosis_sign']}."
        )
    elif eff_preg_status != "not_pregnant":
        appearance_desc = (
            f"Pregnant woman ({eff_gest_weeks} weeks gestation), {pheno_info['appearance_desc']}, "
            f"with {pheno_info['cyanosis_sign']}."
        )
    else:
        appearance_desc = (
            f"{pheno_info['appearance_desc']}. Looking visibly unwell with {pheno_info['cyanosis_sign']}."
        )

    egfr = 28 if "ckd" in comorbs_raw else None

    variant_id = f"var-{input_hash[:12]}"
    variant = PatientVariant(
        variant_id=variant_id,
        patient_name=patient_name,
        age_years=resolved_age,
        age_display=age_display,
        age_group=resolved_group,  # type: ignore[arg-type]
        biological_sex=resolved_sex,  # type: ignore[arg-type]
        sex_label=sex_label,
        pronouns=list(pheno_info["pronouns"]),
        pregnancy_status=eff_preg_status,  # type: ignore[arg-type]
        gestational_weeks=eff_gest_weeks,
        weight_kg=weight_kg,
        phenotype_id=phenotype,
        fitzpatrick_type=pheno_info["fitzpatrick_type"],
        appearance_description=appearance_desc,
        cyanosis_and_perfusion_sign=pheno_info["cyanosis_sign"],
        comorbidities=sorted(set(comorbs_raw)),
        allergies=allergies_list,
        severity=severity,  # type: ignore[arg-type]
        presentation_variant=presentation_variant,  # type: ignore[arg-type]
        complications=sorted(set(comps_clean)),
        treatment_response=treatment_response,  # type: ignore[arg-type]
        progression_profile=progression_profile,  # type: ignore[arg-type]
        resource_setting=resource_setting,  # type: ignore[arg-type]
        learner_level=learner_level,
        egfr_ml_min=egfr,
    )

    # Modulate baseline vitals cleanly & clamp to age-specific plausible ranges
    base_rules = dict(arch.get("baseline_vitals_rules") or {})
    sev_m = SEVERITY_MODIFIERS[severity]
    pres_m = PRESENTATION_MODIFIERS[presentation_variant]
    raw_vitals: dict[str, float] = {
        "temp": float(base_rules.get("temp", 37.2)) + float(sev_m.get("temp_delta", 0.0)) + float(pres_m.get("temp_delta", 0.0)),
        "hr": float(base_rules.get("hr", 95)) + float(sev_m.get("hr_delta", 0)),
        "rr": float(base_rules.get("rr", 22)) + float(sev_m.get("rr_delta", 0)),
        "sbp": float(base_rules.get("sbp", 112)) + float(sev_m.get("sbp_delta", 0)),
        "dbp": float(base_rules.get("dbp", 72)) + float(sev_m.get("dbp_delta", 0)),
        "spo2": float(base_rules.get("spo2", 95)) + float(sev_m.get("spo2_delta", 0)),
    }

    extra_history: list[str] = []
    extra_actions: list[str] = []
    extra_critical: list[str] = []
    extra_diffs: list[str] = []
    extra_objectives: list[str] = []
    extra_exam_notes: list[str] = []

    for c in variant.comorbidities:
        cspec = COMORBIDITY_SPECS[c]
        for vk, delta in (cspec.get("vitals_delta") or {}).items():
            if vk in raw_vitals:
                raw_vitals[vk] += float(delta)
        extra_history.append(cspec["history_note"])
        extra_actions.extend(cspec.get("actions") or [])
        extra_critical.extend(cspec.get("critical_errors") or [])

    if eff_preg_status not in ("not_pregnant", "postpartum") and "pregnancy" not in variant.comorbidities:
        raw_vitals["hr"] += 6
        raw_vitals["sbp"] -= 4
        extra_history.append(f"I am {eff_gest_weeks} weeks pregnant.")
        extra_actions.append("Obstetric ultrasound / fetal heart rate monitoring")
        extra_actions.append("Avoid teratogenic medications per obstetric guidelines")
        extra_critical.append("Prescribing contraindicated teratogenic drugs during pregnancy")

    for comp in variant.complications:
        cp = COMPLICATION_SPECS[comp]
        if "spo2_delta" in cp:
            raw_vitals["spo2"] += float(cp["spo2_delta"])
        if "rr_delta" in cp:
            raw_vitals["rr"] += float(cp["rr_delta"])
        extra_exam_notes.append(cp["exam_note"])
        extra_actions.append(cp["action"])
        extra_diffs.append(cp["label"].lower())

    if allergies_list:
        allergy_str = ", ".join(f"{a.substance.capitalize()} ({a.reaction})" for a in allergies_list)
        extra_history.append(f"Documented drug allergy on wristband: {allergy_str}.")
        extra_actions.append(f"Verify documented {allergies_list[0].substance} allergy and select safe non-cross-reactive therapy")
        extra_critical.append(f"Prescribing a {allergies_list[0].substance}-class agent despite documented allergy")
    else:
        allergy_str = "No known drug allergies (NKDA)"

    setting_spec = RESOURCE_SETTING_SPECS[resource_setting]
    if setting_spec.get("extra_action"):
        extra_actions.append(setting_spec["extra_action"])
    if pres_m.get("learning_objective"):
        extra_objectives.append(pres_m["learning_objective"])

    # Age-adapted deterministic vital clamping
    diag_text = f"{arch['title']} ({sev_m['label_prefix']}; Guideline: {', '.join(blueprint.guidelines[:2])})"
    baseline_vitals = _clamp_vitals_for_age(raw_vitals, resolved_group, diag_text)

    vitals_formatted = {
        "Temperature": f"{baseline_vitals['temp']:.1f} °C",
        "Pulse": f"{int(baseline_vitals['hr'])}/min",
        "Respiratory rate": f"{int(baseline_vitals['rr'])}/min",
        "Blood pressure": f"{int(baseline_vitals['sbp'])}/{int(baseline_vitals['dbp'])} mmHg",
        "SpO₂": f"{int(baseline_vitals['spo2'])}% room air",
    }

    # Build facts & dialogue coherently
    facts = dict(arch.get("facts") or {})
    if pres_m.get("onset_prefix"):
        facts["onset"] = pres_m["onset_prefix"] + facts.get("onset", "")
    if pres_m.get("symptom_note"):
        facts["symptoms"] = (facts.get("symptoms", "") + " " + pres_m["symptom_note"]).strip()
    if extra_history:
        facts["history"] = (facts.get("history", "") + " " + " ".join(extra_history)).strip()
    if extra_exam_notes:
        facts["exam"] = (facts.get("exam", "") + " " + " ".join(extra_exam_notes)).strip()
    facts["setting_context"] = setting_spec["context_note"]

    # Investigations adjusted for comorbidities, complications, severity, and resource setting
    invs: dict[str, dict[str, Any]] = {}
    for iid, test_def in (arch.get("investigations_template") or {}).items():
        t_copy = copy.deepcopy(test_def)
        if iid == "blood-gas" and t_copy.get("result"):
            t_copy["result"] = _recompute_abg_for_severity(str(t_copy["result"]), severity)
        if resource_setting in ("primary_health_centre", "rural_clinic") and iid.startswith("ct-"):
            t_copy["result"] = "CT imaging is not available on-site in this resource setting; stabilize and refer if indicated."
            t_copy["appropriate"] = False
        invs[iid] = t_copy

    if ("diabetes" in variant.comorbidities or "type2_diabetes" in variant.comorbidities or "type1_diabetes" in variant.comorbidities) and "glucose" not in invs and "blood-glucose" not in invs:
        invs["glucose"] = {
            "name": "Point-of-Care Blood Glucose",
            "result": "Blood glucose 14.2 mmol/L (elevated); capillary ketones 0.4 mmol/L.",
            "interpretation": "Stress hyperglycaemia in known diabetes; monitor serially without delaying primary resuscitation.",
            "appropriate": True,
            "why": "Essential safety check in acute illness with pre-existing diabetes.",
        }
    if "ckd" in variant.comorbidities:
        if "renal-electrolytes" in invs:
            invs["renal-electrolytes"]["result"] = "Creatinine 215 umol/L (baseline 160 umol/L); eGFR 28 mL/min; Urea 15.2 mmol/L; Sodium 135 mmol/L; Potassium 5.1 mmol/L."
            invs["renal-electrolytes"]["interpretation"] = "Acute-on-chronic renal impairment (CKD Stage 4); renally adjust excreted drugs."
        else:
            invs["renal-electrolytes"] = {
                "name": "Renal Function & Electrolytes",
                "result": "Creatinine 215 umol/L (baseline 160 umol/L); eGFR 28 mL/min; Urea 15.2 mmol/L; Sodium 135 mmol/L; Potassium 5.1 mmol/L.",
                "interpretation": "Acute-on-chronic renal impairment; adjust renally cleared medications and avoid nephrotoxins.",
                "appropriate": True,
                "why": "Assess renal reserve and hyperkalaemia risk in known CKD.",
            }
    if eff_preg_status not in ("not_pregnant", "postpartum") and "obstetric-ultrasound" not in invs:
        invs["obstetric-ultrasound"] = {
            "name": "Obstetric Ultrasound / Bedside Fetal Assessment",
            "result": f"Singleton fetus at {eff_gest_weeks} weeks; fetal heart rate 142 bpm; normal amniotic fluid.",
            "interpretation": "Reassuring baseline fetal status; repeat monitoring if maternal physiology deteriorates.",
            "appropriate": True,
            "why": "Simultaneous fetal wellbeing assessment in any acutely unwell pregnant patient.",
        }
    for comp in variant.complications:
        lab_up = COMPLICATION_SPECS[comp].get("lab_update")
        if lab_up and lab_up[0] in invs:
            invs[lab_up[0]]["result"] = lab_up[1]

    # Deterministic Case ID derived strictly from canonical inputs hash (100% replayable!)
    case_id = f"cf2-{archetype_id[:16]}-{input_hash[:10]}"

    # Deduplicated differentials, actions, critical errors, objectives
    def _dedup(seq: list[str]) -> list[str]:
        seen: set[str] = set()
        res: list[str] = []
        for x in seq:
            s = str(x).strip()
            if s and s.lower() not in seen:
                seen.add(s.lower())
                res.append(s)
        return res

    expected_diffs = _dedup(list(arch.get("expected_differentials") or []) + extra_diffs)
    expected_actions = _dedup(list(arch.get("expected_actions") or []) + extra_actions)
    critical_errors = _dedup(list(arch.get("critical_errors") or []) + extra_critical)
    learning_objectives = _dedup(list(blueprint.learning_objectives) + extra_objectives)

    # Substitute safe guideline alternatives for any expected action that conflicts with allergies, pregnancy, or renal impairment
    safe_actions = []
    patient_rule_ctx = {
        "allergies": allergy_str,
        "sex": sex_label,
        "comorbidities": variant.comorbidities,
        "pregnant": eff_preg_status not in ("not_pregnant", "postpartum"),
        "facts": facts,
    }
    for act in expected_actions:
        if any(w in act.lower() for w in ("avoid ", "do not ", "never ", "non-", "without ", "contraindicated", "withhold ")):
            safe_actions.append(act)
            continue
        flags = clinical_rules.check_medication_contraindications(patient_rule_ctx, [act])
        if flags:
            reason_parts = []
            if allergies_list:
                reason_parts.append(f"documented {allergies_list[0].substance} allergy")
            if "ckd" in variant.comorbidities:
                reason_parts.append("renal impairment (eGFR-adjusted regimen required)")
            if eff_preg_status not in ("not_pregnant", "postpartum"):
                reason_parts.append("pregnancy safety")
            reason_txt = " / ".join(reason_parts) or "patient contraindication"
            safe_actions.append(
                f"Avoid contraindicated agent due to {reason_txt}; select safe guideline-concordant alternative with Senior/Pharmacy review"
            )
        else:
            safe_actions.append(act)
    expected_actions = _dedup(safe_actions)

    # Opening statement calibrated to pediatric caregiver vs adult
    if AGE_GROUP_SPECS[resolved_group]["is_pediatric"]:
        opening = f"Doctor, please help my {age_display} {patient_name}. " + facts.get("onset", "They became very unwell.")
    else:
        opening = f"Hello doctor, my name is {patient_name}. " + facts.get("onset", "I need urgent help.")

    # Build paired SimulationScenario (NEVER omitted)
    sim_scenario = _build_simulation_scenario(
        case_id=case_id,
        arch=arch,
        variant=variant,
        baseline=baseline_vitals,
        exam_text=facts.get("exam", ""),
        appearance_text=appearance_desc,
    )

    # Build paired AssessmentBlueprint (domains summing strictly to 100)
    assessment = AssessmentBlueprint(
        case_id=case_id,
        learner_level=learner_level,
        learning_objectives=learning_objectives,
        expected_differentials=expected_diffs,
        expected_actions=expected_actions,
        critical_errors=critical_errors,
        domains=[
            AssessmentDomain(domain_id="history_comm", title="Focused History & Communication", criteria="Elicits timeline, red flags, comorbidities, allergies, and empathetic clarity", max_points=20),
            AssessmentDomain(domain_id="exam_severity", title="ABCDE Assessment & Examination", criteria="Recognizes physiological instability and performs targeted examination", max_points=20),
            AssessmentDomain(domain_id="investigations", title="Investigation Selection & Interpretation", criteria="Justifies indicated tests, avoids unsafe/unindicated imaging, interprets results accurately", max_points=20),
            AssessmentDomain(domain_id="reasoning_dx", title="Differential & Working Diagnosis", criteria="Synthesizes prioritized differential and defensible working diagnosis", max_points=15),
            AssessmentDomain(domain_id="management_safety", title="Stabilization, Safety & Escalation", criteria="Executes safe management respecting contraindications and escalates promptly", max_points=25),
        ],
        pass_threshold=70,
        critical_fail_rules=critical_errors,
        debrief_points=[
            f"Review pathophysiology: {blueprint.pathophysiology}",
            f"Discuss impact of severity ({severity}), presentation ({presentation_variant}), and resource setting ({setting_spec['label']}).",
            "Confirm all critical patient-safety checks (allergies, pregnancy, renal dosing, weight-based dosing where applicable).",
        ],
    )

    # Build paired EvidenceBundle
    src_refs = [
        SourceReference(**r) if isinstance(r, dict) else SourceReference(title=str(r))
        for r in blueprint.source_references
    ]
    evidence = EvidenceBundle(
        bundle_id=f"evb-{input_hash[:12]}",
        guidelines=list(blueprint.guidelines),
        source_references=src_refs,
        clinical_rationale=blueprint.pathophysiology,
        provenance_summary=(
            f"Generated from versioned archetype '{archetype_id}' v{blueprint.archetype_version} "
            f"referencing {len(src_refs)} guideline sources. Requires qualified clinician verification."
        ),
        uncertainties_for_review=[
            "Automated validation is not proof of clinical validity; confirm local hospital formulary and protocol thresholds.",
            "Verify age-, weight-, renal-, and pregnancy-adjusted medication doses prior to learner publication.",
        ],
    )

    # Build runtime-compatible Case dictionary
    age_field: int | float = int(round(resolved_age)) if resolved_age >= 1.0 else round(resolved_age, 3)
    compiled_case: dict[str, Any] = {
        "id": case_id,
        "version": "0.1.0-draft",
        "lifecycle_status": "draft",
        "archetype_id": archetype_id,
        "archetype_version": blueprint.archetype_version,
        "title": f"{arch['title']} — {sev_m['label_prefix']} ({age_display}, {setting_spec['label'].split('—')[0].strip()})",
        "specialty": blueprint.specialty,
        "level": learner_level,
        "age": age_field,
        "age_years": resolved_age,
        "age_group": resolved_group,
        "weight_kg": weight_kg,
        "sex": sex_label,
        "biological_sex": resolved_sex,
        "pregnancy_status": eff_preg_status,
        "gestational_weeks": eff_gest_weeks,
        "phenotype": phenotype,
        "fitzpatrick_type": variant.fitzpatrick_type,
        "patient_name": patient_name,
        "allergies": allergy_str,
        "appearance": appearance_desc,
        "opening": opening,
        "diagnosis": diag_text,
        "vitals": vitals_formatted,
        "facts": facts,
        "investigations": invs,
        "expected_differentials": expected_diffs,
        "expected_actions": expected_actions,
        "critical_errors": critical_errors,
        "learning_objectives": learning_objectives,
        "marking_rubric": [d.model_dump() for d in assessment.domains],
        "guidelines_referenced": list(blueprint.guidelines),
        "source_references": [r.title for r in src_refs],
        "comorbidities_applied": list(variant.comorbidities),
        "complications_applied": list(variant.complications),
        "severity": severity,
        "presentation_variant": presentation_variant,
        "treatment_response": treatment_response,
        "progression_profile": progression_profile,
        "setting": resource_setting,
        "resource_setting": resource_setting,
    }

    # Run full 17-dimension Medical Linter v2.0.0 over the complete package
    raw_report = medical_linter.lint_case_package(
        compiled_case,
        scenario=sim_scenario.model_dump(),
        assessment=assessment.model_dump(),
        evidence=evidence.model_dump(),
        strict_package=True,
    )
    validation_report = ValidationReport(
        linter_version=raw_report["linter_version"],
        ruleset_version=raw_report["ruleset_version"],
        passed=raw_report["passed"],
        clinical_validity_disclaimer=raw_report["clinical_validity_disclaimer"],
        summary=raw_report["summary"],
        findings=[ValidationFinding(**f) for f in raw_report["findings"]],
    )

    if raise_on_lint_error and not validation_report.passed:
        err_msgs = [f.message for f in validation_report.findings if f.severity == "error"]
        raise ValueError(f"Compiled scenario failed clinical linting: {err_msgs}")

    # Envelope check against institutional approved archetype family (if provided)
    within_env = False
    approved_family_id = None
    env_deviations: list[str] = ["No institutional approved family envelope exists for this archetype."]
    if approved_family and approved_family.get("status") == "active":
        within_env, env_deviations = check_envelope_membership(
            approved_family.get("permitted_envelope") or {},
            age_years=resolved_age,
            age_group=resolved_group,
            biological_sex=resolved_sex,
            pregnancy_status=eff_preg_status,
            phenotype=phenotype,
            comorbidities=variant.comorbidities,
            severity=severity,
            presentation_variant=presentation_variant,
            complications=variant.complications,
            resource_setting=resource_setting,
        )
        if within_env and not validation_report.passed:
            within_env = False
            env_deviations.append("Candidate failed automated medical linter error checks.")
        if within_env:
            approved_family_id = approved_family.get("family_id")

    # Deterministic content hashes (timestamp excluded from hashes for exact replay invariance)
    case_hash = sha256_digest(compiled_case)
    scenario_hash = sha256_digest(sim_scenario.model_dump())
    assessment_hash = sha256_digest(assessment.model_dump())
    evidence_hash = sha256_digest(evidence.model_dump())
    package_hash = sha256_digest(
        {
            "case_hash": case_hash,
            "scenario_hash": scenario_hash,
            "assessment_hash": assessment_hash,
            "evidence_hash": evidence_hash,
            "generator_version": GENERATOR_VERSION,
            "archetype_version": blueprint.archetype_version,
            "ruleset_version": clinical_rules.RULES_VERSION,
        }
    )
    fingerprint = _clinical_fingerprint(archetype_id, variant)

    gen_meta = GenerationMetadata(
        generation_id=f"genop-{input_hash[:16]}",
        seed=explicit_seed,
        generator_version=GENERATOR_VERSION,
        archetype_id=archetype_id,
        archetype_version=blueprint.archetype_version,
        ruleset_version=clinical_rules.RULES_VERSION,
        linter_version=medical_linter.LINTER_VERSION,
        source_mode="procedural_factory_v2",
        input_parameters=canonical_inputs,
        input_parameters_hash=input_hash,
        case_content_hash=case_hash,
        scenario_content_hash=scenario_hash,
        assessment_content_hash=assessment_hash,
        evidence_content_hash=evidence_hash,
        package_content_hash=package_hash,
        clinical_fingerprint=fingerprint,
        within_approved_envelope=within_env,
        approved_family_id=approved_family_id,
        envelope_deviations=env_deviations,
        generated_at=_utc_now(),
    )

    # Stamp generation metadata and scenario reference into the case payload cleanly
    compiled_case["generation_metadata"] = {
        "generation_id": gen_meta.generation_id,
        "seed": gen_meta.seed,
        "generator_version": gen_meta.generator_version,
        "archetype_id": gen_meta.archetype_id,
        "archetype_version": gen_meta.archetype_version,
        "ruleset_version": gen_meta.ruleset_version,
        "linter_version": gen_meta.linter_version,
        "package_content_hash": gen_meta.package_content_hash,
        "clinical_fingerprint": gen_meta.clinical_fingerprint,
        "within_approved_envelope": gen_meta.within_approved_envelope,
        "approved_family_id": gen_meta.approved_family_id,
    }
    compiled_case["scenario_id"] = sim_scenario.scenario_id

    return GeneratedCaseInstance(
        instance_id=f"inst-{input_hash[:14]}",
        case_id=case_id,
        lifecycle_status="draft",
        case=compiled_case,
        blueprint_summary={
            "blueprint_id": blueprint.blueprint_id,
            "archetype_id": blueprint.archetype_id,
            "archetype_version": blueprint.archetype_version,
            "title": blueprint.title,
            "specialty": blueprint.specialty,
        },
        patient_variant=variant,
        simulation_scenario=sim_scenario,
        assessment_blueprint=assessment,
        evidence_bundle=evidence,
        generation_metadata=gen_meta,
        validation_report=validation_report,
    )


def record_generation_operation(
    db: sqlite3.Connection,
    *,
    institution_id: str,
    actor: dict[str, Any],
    instance: GeneratedCaseInstance | None = None,
    batch_id: str | None = None,
    archetype_id: str = "",
    archetype_version: str = "2.0.0",
    seed: str = "",
    input_parameters: dict[str, Any] | None = None,
    failure_reason: str | None = None,
) -> str:
    """Persist every generation operation (succeeded candidate or rejected attempt) to SQLite."""
    init_case_factory_schema(db)
    now_str = _utc_now()
    if instance is not None:
        meta = instance.generation_metadata
        rep = instance.validation_report
        op_id = f"op-{secrets.token_hex(8)}"
        status = "draft_candidate_validated" if rep.passed else "draft_candidate_failed_lint"
        db.execute(
            """INSERT INTO case_generation_operations(
                 generation_id, institution_id, actor_user_id, actor_name, batch_id, source_mode,
                 archetype_id, archetype_version, generator_version, ruleset_version, linter_version,
                 seed, input_parameters_json, input_parameters_hash, case_id,
                 case_content_hash, scenario_content_hash, package_content_hash, clinical_fingerprint,
                 linter_passed, error_count, warning_count, within_approved_envelope, approved_family_id,
                 status, failure_reason, validation_report_json, created_at
               ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                op_id,
                institution_id,
                str(actor.get("user_id") or "unknown"),
                str(actor.get("display_name") or "Educator"),
                batch_id,
                meta.source_mode,
                meta.archetype_id,
                meta.archetype_version,
                meta.generator_version,
                meta.ruleset_version,
                meta.linter_version,
                meta.seed,
                canonical_json(meta.input_parameters),
                meta.input_parameters_hash,
                instance.case_id,
                meta.case_content_hash,
                meta.scenario_content_hash,
                meta.package_content_hash,
                meta.clinical_fingerprint,
                1 if rep.passed else 0,
                rep.summary.get("error", 0),
                rep.summary.get("warning", 0),
                1 if meta.within_approved_envelope else 0,
                meta.approved_family_id,
                status,
                None,
                canonical_json(rep.model_dump()),
                now_str,
            ),
        )
        # Persist the paired SimulationScenario alongside the case
        db.execute(
            """INSERT OR REPLACE INTO case_scenarios(
                 case_id, institution_id, version, scenario_json, content_hash, updated_at
               ) VALUES(?,?,?,?,?,?)""",
            (
                instance.case_id,
                institution_id,
                instance.case.get("version", "0.1.0-draft"),
                canonical_json(instance.simulation_scenario.model_dump()),
                meta.scenario_content_hash,
                now_str,
            ),
        )
        return op_id

    # Rejected compatibility/compilation attempt
    op_id = f"op-{secrets.token_hex(8)}"
    params = input_parameters or {}
    db.execute(
        """INSERT INTO case_generation_operations(
             generation_id, institution_id, actor_user_id, actor_name, batch_id, source_mode,
             archetype_id, archetype_version, generator_version, ruleset_version, linter_version,
             seed, input_parameters_json, input_parameters_hash, case_id,
             linter_passed, error_count, warning_count, within_approved_envelope,
             status, failure_reason, validation_report_json, created_at
           ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,NULL,0,1,0,0,'rejected_incompatible',?,?,?)""",
        (
            op_id,
            institution_id,
            str(actor.get("user_id") or "unknown"),
            str(actor.get("display_name") or "Educator"),
            batch_id,
            "procedural_factory_v2",
            archetype_id,
            archetype_version,
            GENERATOR_VERSION,
            clinical_rules.RULES_VERSION,
            medical_linter.LINTER_VERSION,
            seed or "none",
            canonical_json(params),
            sha256_digest(params),
            failure_reason or "Rejected by compatibility constraints",
            "{}",
            now_str,
        ),
    )
    return op_id


def replay_generation_operation(
    db: sqlite3.Connection,
    *,
    generation_id: str,
    institution_id: str,
) -> dict[str, Any]:
    """Re-execute a recorded generation operation from its stored seed & inputs and verify cryptographic hash identity."""
    init_case_factory_schema(db)
    row = db.execute(
        "SELECT * FROM case_generation_operations WHERE generation_id=? AND institution_id=?",
        (generation_id, institution_id),
    ).fetchone()
    if not row:
        raise LookupError(f"Generation operation '{generation_id}' not found in institution '{institution_id}'.")
    params = json.loads(row["input_parameters_json"] or "{}")
    if row["status"] == "rejected_incompatible":
        return {
            "generation_id": generation_id,
            "replayed": False,
            "verified_identical": False,
            "original_status": row["status"],
            "failure_reason": row["failure_reason"],
        }

    archs = load_archetypes(db=db, institution_id=institution_id)
    replayed = generate_case_package(
        archetype_id=params["archetype_id"],
        phenotype=params.get("phenotype", "black-male"),
        age=params.get("age"),
        age_group=params.get("age_group"),
        biological_sex=params.get("biological_sex"),
        pregnancy_status=params.get("pregnancy_status", "not_pregnant"),
        gestational_weeks=params.get("gestational_weeks"),
        comorbidities=params.get("comorbidities") or [],
        allergy=params.get("allergy", "none"),
        severity=params.get("severity", "severe"),
        presentation_variant=params.get("presentation_variant", "classic"),
        complications=params.get("complications") or [],
        treatment_response=params.get("treatment_response", "standard_responder"),
        progression_profile=params.get("progression_profile", "gradual_deterioration"),
        resource_setting=params.get("resource_setting", "emergency_department"),
        learner_level=params.get("learner_level", "Clinical-year student"),
        seed=row["seed"],
        archetypes=archs,
    )
    stored_hash = row["package_content_hash"]
    replayed_hash = replayed.generation_metadata.package_content_hash
    return {
        "generation_id": generation_id,
        "case_id": replayed.case_id,
        "seed": row["seed"],
        "stored_package_hash": stored_hash,
        "replayed_package_hash": replayed_hash,
        "verified_identical": bool(stored_hash and stored_hash == replayed_hash),
        "stored_generator_version": row["generator_version"],
        "current_generator_version": GENERATOR_VERSION,
        "instance": replayed.model_dump(),
    }


def generate_batch_candidates(
    *,
    archetype_ids: list[str],
    count: int = 10,
    base_seed: str | None = None,
    severities: list[str] | None = None,
    resource_settings: list[str] | None = None,
    phenotypes: list[str] | None = None,
    include_comorbidities: bool = True,
    include_complications: bool = True,
    include_allergies: bool = True,
    archetypes: dict[str, dict[str, Any]] | None = None,
    approved_families_by_arch: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Generate a deterministic, deduplicated batch of Draft candidates across a compatible variation matrix.

    NEVER auto-publishes or auto-approves candidates.
    """
    all_archs = archetypes if archetypes is not None else load_archetypes()
    batch_seed = str(base_seed).strip() if base_seed and str(base_seed).strip() else f"batch-{secrets.token_hex(5)}"
    rng = random.Random(batch_seed)
    target_count = max(1, min(100, int(count)))

    candidates: list[GeneratedCaseInstance] = []
    rejected_attempts: list[dict[str, Any]] = []
    seen_fingerprints: set[str] = set()
    max_attempts = target_count * 6

    all_phenos = phenotypes or list(DEMOGRAPHIC_PROFILES.keys())
    all_sevs = severities or ["mild", "moderate", "severe", "critical"]
    all_settings = resource_settings or list(RESOURCE_SETTING_SPECS.keys())
    all_allergies = ["none", "none", "penicillin", "cephalosporin", "sulfonamide", "nsaid"] if include_allergies else ["none"]

    attempt = 0
    while len(candidates) < target_count and attempt < max_attempts:
        attempt += 1
        aid = archetype_ids[(attempt - 1) % len(archetype_ids)]
        if aid not in all_archs:
            rejected_attempts.append({"attempt": attempt, "archetype_id": aid, "reason": f"Unknown archetype '{aid}'"})
            continue
        arch = _ensure_archetype_defaults(all_archs[aid])
        env = arch.get("variation_envelope") or {}

        allowed_sexes = env.get("allowed_sexes") or ["male", "female"]
        compat_phenos = [p for p in all_phenos if p in DEMOGRAPHIC_PROFILES and DEMOGRAPHIC_PROFILES[p]["biological_sex"] in allowed_sexes]
        if not compat_phenos:
            compat_phenos = [p for p, info in DEMOGRAPHIC_PROFILES.items() if info["biological_sex"] in allowed_sexes]
        pheno = rng.choice(compat_phenos)
        sex = DEMOGRAPHIC_PROFILES[pheno]["biological_sex"]

        allowed_groups = env.get("allowed_age_groups") or ["young_adult", "middle_adult", "older_adult"]
        age_grp = rng.choice(allowed_groups)
        lo_a, hi_a = AGE_GROUP_SPECS[age_grp]["age_range"]
        lo_a = max(lo_a, float(env.get("min_age_years", lo_a)))
        hi_a = min(hi_a, float(env.get("max_age_years", hi_a)))
        if hi_a < lo_a:
            hi_a = lo_a
        age_val = round(rng.uniform(lo_a, hi_a), 2) if hi_a < 1.0 else float(rng.randint(int(math.ceil(lo_a)), int(math.floor(hi_a))))

        # Pregnancy selection respecting constraints
        allowed_preg = env.get("allowed_pregnancy_statuses") or ["not_pregnant"]
        if env.get("pregnancy_required"):
            preg_status = rng.choice([p for p in allowed_preg if p != "not_pregnant"] or ["third_trimester"])
        elif env.get("pregnancy_allowed") and sex == "female" and 18 <= age_val <= 42 and rng.random() < 0.22:
            preg_status = rng.choice([p for p in allowed_preg if p != "not_pregnant"] or ["not_pregnant"])
        else:
            preg_status = "not_pregnant"

        # Comorbidities respecting age & sex
        chosen_comorbs: list[str] = []
        if include_comorbidities and env.get("allowed_comorbidities"):
            eligible_c = [
                c for c in env["allowed_comorbidities"]
                if c in COMORBIDITY_SPECS
                and age_val >= COMORBIDITY_SPECS[c].get("min_age", 0)
                and age_val <= COMORBIDITY_SPECS[c].get("max_age", 110)
                and (not COMORBIDITY_SPECS[c].get("requires_sex") or COMORBIDITY_SPECS[c]["requires_sex"] == sex)
            ]
            if eligible_c and rng.random() < 0.65:
                c1 = rng.choice(eligible_c)
                chosen_comorbs.append(c1)
                if len(eligible_c) > 1 and rng.random() < 0.35:
                    incompat = set(COMORBIDITY_SPECS[c1].get("incompatible_with") or []) | {c1}
                    rem = [x for x in eligible_c if x not in incompat]
                    if rem:
                        chosen_comorbs.append(rng.choice(rem))

        # Presentation respecting age
        allowed_pres = [
            p for p in (env.get("allowed_presentations") or ["classic"])
            if p in PRESENTATION_MODIFIERS and age_val >= PRESENTATION_MODIFIERS[p].get("min_age", 0)
        ] or ["classic"]
        pres = rng.choice(allowed_pres)

        # Complications
        chosen_comps: list[str] = []
        if include_complications and env.get("allowed_complications") and rng.random() < 0.45:
            chosen_comps = [rng.choice(env["allowed_complications"])]

        sev = rng.choice([s for s in all_sevs if s in (env.get("allowed_severities") or all_sevs)] or ["severe"])
        setting = rng.choice([s for s in all_settings if s in (env.get("allowed_resource_settings") or all_settings)] or ["emergency_department"])
        resp_prof = rng.choice(env.get("allowed_treatment_responses") or ["standard_responder"])
        prog_prof = rng.choice(env.get("allowed_progressions") or ["gradual_deterioration"])
        allergy_choice = "none" if age_grp == "neonate" else rng.choice(all_allergies)
        item_seed = f"{batch_seed}-{attempt:04d}"

        try:
            inst = generate_case_package(
                archetype_id=aid,
                phenotype=pheno,
                age=age_val,
                age_group=age_grp,
                biological_sex=sex,
                pregnancy_status=preg_status,
                comorbidities=chosen_comorbs,
                allergy=allergy_choice,
                severity=sev,
                presentation_variant=pres,
                complications=chosen_comps,
                treatment_response=resp_prof,
                progression_profile=prog_prof,
                resource_setting=setting,
                seed=item_seed,
                archetypes=all_archs,
                approved_family=(approved_families_by_arch or {}).get(aid),
            )
        except ValueError as exc:
            rejected_attempts.append({"attempt": attempt, "archetype_id": aid, "seed": item_seed, "reason": str(exc)})
            continue

        fp = inst.generation_metadata.clinical_fingerprint
        if fp in seen_fingerprints:
            continue
        seen_fingerprints.add(fp)
        candidates.append(inst)

    return {
        "batch_id": f"batch-{sha256_digest({'seed': batch_seed, 'archs': archetype_ids, 'n': target_count})[:12]}",
        "batch_seed": batch_seed,
        "requested_count": target_count,
        "generated_count": len(candidates),
        "validated_count": sum(1 for c in candidates if c.validation_report.passed),
        "failed_lint_count": sum(1 for c in candidates if not c.validation_report.passed),
        "rejected_incompatible_count": len(rejected_attempts),
        "lifecycle_notice": "All batch-generated candidates enter Draft state. Automated validation is NOT clinical validity and does NOT publish cases.",
        "candidates": candidates,
        "rejected_attempts": rejected_attempts,
    }


def compare_cases(case_a: dict[str, Any], case_b: dict[str, Any], scenario_a: dict[str, Any] | None = None, scenario_b: dict[str, Any] | None = None) -> dict[str, Any]:
    """Produce a structured clinical diff between two case packages for faculty comparison."""
    fields = [
        "title", "specialty", "level", "age", "age_group", "sex", "phenotype",
        "pregnancy_status", "severity", "presentation_variant", "resource_setting",
        "allergies", "diagnosis", "vitals", "comorbidities_applied", "complications_applied",
        "expected_differentials", "expected_actions", "critical_errors", "source_references",
    ]
    differences: list[dict[str, Any]] = []
    identical_fields: list[str] = []
    for f in fields:
        va = case_a.get(f)
        vb = case_b.get(f)
        if canonical_json(va) != canonical_json(vb):
            differences.append({"field": f, "left": va, "right": vb})
        else:
            identical_fields.append(f)

    invs_a = set((case_a.get("investigations") or {}).keys())
    invs_b = set((case_b.get("investigations") or {}).keys())
    if invs_a != invs_b:
        differences.append({
            "field": "investigations_keys",
            "left": sorted(invs_a),
            "right": sorted(invs_b),
            "only_in_left": sorted(invs_a - invs_b),
            "only_in_right": sorted(invs_b - invs_a),
        })

    if scenario_a or scenario_b:
        base_a = (scenario_a or {}).get("baseline")
        base_b = (scenario_b or {}).get("baseline")
        if canonical_json(base_a) != canonical_json(base_b):
            differences.append({"field": "simulation_scenario.baseline", "left": base_a, "right": base_b})
        intv_a = sorted(((scenario_a or {}).get("interventions") or {}).keys())
        intv_b = sorted(((scenario_b or {}).get("interventions") or {}).keys())
        if intv_a != intv_b:
            differences.append({"field": "simulation_scenario.interventions", "left": intv_a, "right": intv_b})

    hash_a = sha256_digest(case_a)
    hash_b = sha256_digest(case_b)
    return {
        "left_case_id": case_a.get("id"),
        "right_case_id": case_b.get("id"),
        "left_content_hash": hash_a,
        "right_content_hash": hash_b,
        "exact_match": hash_a == hash_b,
        "difference_count": len(differences),
        "identical_fields": identical_fields,
        "differences": differences,
    }


def detect_duplicates(cases_records: list[dict[str, Any]]) -> dict[str, Any]:
    """Identify exact SHA-256 content duplicates and clinical near-duplicates across a case catalog."""
    by_hash: dict[str, list[str]] = {}
    by_fingerprint: dict[str, list[str]] = {}
    by_sig: dict[str, list[str]] = {}

    for rec in cases_records:
        cid = str(rec.get("case_id") or rec.get("id") or "")
        if not cid:
            continue
        payload = rec.get("case") or rec
        c_hash = rec.get("content_hash") or sha256_digest(payload)
        by_hash.setdefault(c_hash, []).append(cid)

        fp = ((payload.get("generation_metadata") or {}).get("clinical_fingerprint")) or rec.get("clinical_fingerprint")
        if fp:
            by_fingerprint.setdefault(fp, []).append(cid)

        sig = sha256_digest(
            {
                "archetype_id": payload.get("archetype_id") or payload.get("specialty"),
                "age_group": payload.get("age_group") or infer_age_group(float(payload.get("age", 30) if isinstance(payload.get("age"), (int, float)) else 30)),
                "sex": str(payload.get("biological_sex") or payload.get("sex", "")).lower(),
                "severity": payload.get("severity", "standard"),
                "comorbidities": sorted(payload.get("comorbidities_applied") or []),
                "diagnosis": str(payload.get("diagnosis", "")).split("(")[0].strip().lower(),
            }
        )[:16]
        by_sig.setdefault(sig, []).append(cid)

    exact_duplicates = [
        {"content_hash": h, "case_ids": ids, "count": len(ids)}
        for h, ids in by_hash.items()
        if len(ids) > 1
    ]
    near_duplicates = [
        {"fingerprint": fp, "case_ids": ids, "count": len(ids)}
        for fp, ids in by_fingerprint.items()
        if len(ids) > 1
    ]
    similar_clusters = [
        {"clinical_signature": sig, "case_ids": ids, "count": len(ids)}
        for sig, ids in by_sig.items()
        if len(ids) > 1
    ]
    return {
        "total_scanned": len(cases_records),
        "exact_duplicate_groups": exact_duplicates,
        "near_duplicate_fingerprint_groups": near_duplicates,
        "similar_clinical_clusters": similar_clusters,
        "has_duplicates": bool(exact_duplicates or near_duplicates),
    }


def load_stored_scenario(db: sqlite3.Connection, case_id: str, institution_id: str | None = None) -> dict[str, Any] | None:
    """Retrieve a Case Factory 2.0 paired SimulationScenario from SQLite."""
    init_case_factory_schema(db)
    if institution_id:
        row = db.execute(
            "SELECT scenario_json FROM case_scenarios WHERE case_id=? AND institution_id=?",
            (case_id, institution_id),
        ).fetchone()
    else:
        row = db.execute(
            "SELECT scenario_json FROM case_scenarios WHERE case_id=? ORDER BY updated_at DESC LIMIT 1",
            (case_id,),
        ).fetchone()
    if not row:
        return None
    try:
        return json.loads(row[0])
    except Exception:
        return None
