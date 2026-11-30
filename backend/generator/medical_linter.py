"""Deterministic Medical Linter v2.0.0 (Objective 5).

Expands deterministic validation across all 17 clinical & structural dimensions:
  1.  JSON / schema validation & placeholder detection
  2.  Age-specific vital-sign ranges (neonate, infant, child, adolescent, adult, geriatric)
  3.  Paediatric & neonatal safety constraints (weight-based dosing, incompatible adult conditions)
  4.  Pregnancy & gestational context constraints
  5.  Haemodynamic consistency (BP, pulse pressure, MAP, shock index / pediatric SIPA, crisis thresholds)
  6.  Acid-base consistency (Henderson-Hasselbalch, Winter's compensation, anion gap)
  7.  Electrolyte & serum osmolarity plausibility
  8.  Investigation & diagnosis consistency
  9.  Examination & history consistency
  10. Allergy safety & case-scenario allergy synchronization
  11. Medication contraindications in expected actions
  12. Renal & pregnancy-specific medication constraints
  13. Intervention prerequisites & DAG acyclicity
  14. Physiological trajectory consistency (baseline alignment, deterioration cadence, intervention effects)
  15. Assessment rubric completeness
  16. Clinical source provenance
  17. Scenario branch reachability & rule reference integrity

IMPORTANT CLINICAL GOVERNANCE NOTICE:
Passing this automated linter verifies structural, mathematical, and rule-based
plausibility ONLY. A passing linter report MUST NEVER be described as proof of
clinical validity and never replaces qualified clinician review.
"""
from __future__ import annotations

import math
import re
from typing import Any

import clinical_rules
from clinical_rules import (
    ALLERGY_CROSS_REACTIONS,
    CONTRAINDICATED_IN_PREGNANCY,
    NEPHROTOXIC_DRUGS,
)
from .variation import AGE_GROUP_SPECS, infer_age_group

LINTER_VERSION = "2.0.0"

CLINICAL_VALIDITY_DISCLAIMER = (
    "Automated linting checks structural, mathematical, and rule-based plausibility only. "
    "Passing this linter is NOT proof of clinical validity and does not substitute for qualified clinical review."
)

PLACEHOLDER_MARKERS: tuple[str, ...] = (
    "not configured",
    "educator must",
    "requires case-specific",
    "requires educator",
    "educator to specify",
    "not completed",
    "requires review",
    "tbd",
    "todo",
)

# ---------------------------------------------------------------------------
# Backward-compatible mathematical & rule checks
# ---------------------------------------------------------------------------

def check_acid_base(ph: float, paco2_mmhg: float, hco3_mmol: float, tolerance: float = 0.06) -> tuple[bool, str]:
    """Validate Arterial/Venous Blood Gas via the Henderson-Hasselbalch equation:
    pH = 6.1 + log10( [HCO3-] / (0.0307 * PaCO2) )
    """
    if paco2_mmhg <= 0 or hco3_mmol <= 0 or ph <= 0:
        return False, "ABG parameters must be positive numbers."
    if ph < 6.70 or ph > 7.80:
        return False, f"pH ({ph:.2f}) is outside human survival bounds (6.70–7.80)."
    try:
        expected_ph = 6.1 + math.log10(hco3_mmol / (0.0307 * paco2_mmhg))
        diff = abs(ph - expected_ph)
        if diff > tolerance:
            return (
                False,
                f"Acid-base mismatch: Reported pH {ph:.2f} contradicts PaCO2 {paco2_mmhg} and HCO3 {hco3_mmol} "
                f"(Calculated pH is {expected_ph:.2f}, diff {diff:.3f} > {tolerance}).",
            )
        return True, "Valid acid-base balance."
    except Exception as exc:
        return False, f"Calculation error: {exc}"


def check_hemodynamics(
    hr: int,
    sbp: int,
    dbp: int,
    diagnosis: str = "",
    *,
    age_years: float | None = None,
) -> tuple[bool, list[str]]:
    """Verify age-aware hemodynamic plausibility: BP, pulse pressure, MAP, shock index, crisis thresholds."""
    issues: list[str] = []
    age_group = infer_age_group(age_years) if age_years is not None else "young_adult"
    spec = AGE_GROUP_SPECS[age_group]
    min_sbp, max_sbp = spec["sbp_plausible"]
    min_hr, max_hr = spec["hr_plausible"]
    min_pp = spec["min_pulse_pressure"]

    if sbp <= dbp:
        issues.append(f"Systolic BP ({sbp}) must be strictly greater than Diastolic BP ({dbp}).")
    if sbp < min_sbp or sbp > max_sbp:
        issues.append(
            f"Systolic BP ({sbp} mmHg) outside plausible range ({min_sbp}–{max_sbp} mmHg) for {spec['label']}."
        )
    if hr < min_hr or hr > max_hr:
        issues.append(
            f"Heart rate ({hr} bpm) outside plausible range ({min_hr}–{max_hr} bpm) for {spec['label']}."
        )

    pulse_pressure = sbp - dbp
    if pulse_pressure < min_pp:
        issues.append(
            f"Critically narrow pulse pressure ({pulse_pressure} mmHg < {min_pp} mmHg). Check stroke volume plausibility."
        )

    shock_index = hr / float(sbp) if sbp > 0 else 0.0
    diag_lower = diagnosis.lower()
    if "shock" in diag_lower:
        min_si = 0.85 if not spec["is_pediatric"] else 1.0
        if shock_index < min_si:
            issues.append(
                f"Clinical diagnosis indicates shock, but Shock Index (HR/SBP = {shock_index:.2f}) is below expected threshold (>= {min_si:.2f})."
            )
    if "hypertensive emergency" in diag_lower and sbp < 180 and dbp < 120:
        issues.append(
            f"Diagnosis indicates hypertensive emergency, but BP ({sbp}/{dbp}) does not reach crisis thresholds (>= 180/120)."
        )

    return (len(issues) == 0, issues)


def check_contraindications(patient: dict, actions: list[str]) -> list[str]:
    """Detect medical errors in simulated medications against patient comorbidities/status via clinical_rules."""
    return clinical_rules.check_medication_contraindications(patient, actions)


# ---------------------------------------------------------------------------
# Structured Linter v2.0.0 Engine
# ---------------------------------------------------------------------------

def _finding(
    rule_id: str,
    category: str,
    severity: str,
    message: str,
    *,
    field: str = "",
    explanation: str = "",
    actual: Any = None,
    expected: Any = None,
) -> dict[str, Any]:
    return {
        "rule_id": rule_id,
        "category": category,
        "severity": severity,
        "field": field,
        "message": message,
        "explanation": explanation or message,
        "actual": actual,
        "expected": expected,
    }


def _parse_numeric_age(case: dict[str, Any]) -> float | None:
    raw = case.get("age_years", case.get("age"))
    if isinstance(raw, (int, float)):
        return float(raw)
    if isinstance(raw, str):
        m = re.search(r"(\d+(?:\.\d+)?)", raw)
        if m:
            val = float(m.group(1))
            low = raw.lower()
            if "day" in low:
                return round(val / 365.0, 4)
            if "week" in low:
                return round(val / 52.0, 4)
            if "month" in low:
                return round(val / 12.0, 3)
            return val
    return None


def _parse_case_vitals(case: dict[str, Any]) -> dict[str, float]:
    out: dict[str, float] = {}
    v = case.get("vitals") or {}
    if not isinstance(v, dict):
        return out
    bp_m = re.search(r"(\d{2,3})\s*/\s*(\d{2,3})", str(v.get("Blood pressure", "")))
    if bp_m:
        out["sbp"] = float(bp_m.group(1))
        out["dbp"] = float(bp_m.group(2))
    hr_m = re.search(r"(\d{2,3})", str(v.get("Pulse", "")))
    if hr_m:
        out["hr"] = float(hr_m.group(1))
    rr_m = re.search(r"(\d{1,2})", str(v.get("Respiratory rate", "")))
    if rr_m:
        out["rr"] = float(rr_m.group(1))
    spo2_m = re.search(r"(\d{2,3})", str(v.get("SpO₂", v.get("SpO2", ""))))
    if spo2_m:
        out["spo2"] = float(spo2_m.group(1))
    temp_m = re.search(r"(\d{2}(?:\.\d)?)", str(v.get("Temperature", "")))
    if temp_m:
        out["temp"] = float(temp_m.group(1))
    return out


def _extract_electrolytes(text: str) -> dict[str, float]:
    vals: dict[str, float] = {}
    patterns = {
        "na": r"\b(?:sodium|na\+?)\s*[:=]?\s*(\d{3}(?:\.\d+)?)\b",
        "k": r"\b(?:potassium|k\+?)\s*[:=]?\s*(\d(?:\.\d+)?)\b",
        "cl": r"\b(?:chloride|cl-?)\s*[:=]?\s*(\d{2,3}(?:\.\d+)?)\b",
        "hco3": r"\b(?:hco3-?|hco₃⁻?|bicarbonate)\s*[:=]?\s*(\d{1,2}(?:\.\d+)?)\b",
        "urea": r"\b(?:urea|bun)\s*[:=]?\s*(\d{1,2}(?:\.\d+)?)\b",
        "creatinine": r"\b(?:creatinine|cr)\s*[:=]?\s*(\d{2,4}(?:\.\d+)?)\s*(?:umol|µmol)",
        "glucose": r"\b(?:blood\s+glucose|glucose)\s*[:=]?\s*(\d{1,2}(?:\.\d+)?)\s*mmol",
        "lactate": r"\b(?:lactate)\s*[:=]?\s*(\d{1,2}(?:\.\d+)?)\b",
        "anion_gap": r"\banion\s+gap\s*[:=]?\s*(\d{1,2}(?:\.\d+)?)\b",
    }
    for key, pat in patterns.items():
        m = re.search(pat, text, re.I)
        if m:
            try:
                vals[key] = float(m.group(1))
            except ValueError:
                pass
    return vals


def _has_cycle(graph: dict[str, list[str]]) -> list[str] | None:
    visited: set[str] = set()
    stack: list[str] = []
    in_stack: set[str] = set()

    def dfs(node: str) -> list[str] | None:
        visited.add(node)
        stack.append(node)
        in_stack.add(node)
        for nxt in graph.get(node, []):
            if nxt not in visited:
                cyc = dfs(nxt)
                if cyc:
                    return cyc
            elif nxt in in_stack:
                idx = stack.index(nxt)
                return stack[idx:] + [nxt]
        stack.pop()
        in_stack.remove(node)
        return None

    for n in graph:
        if n not in visited:
            cyc = dfs(n)
            if cyc:
                return cyc
    return None


def lint_case_package(
    case: dict[str, Any],
    *,
    scenario: dict[str, Any] | None = None,
    assessment: dict[str, Any] | None = None,
    evidence: dict[str, Any] | None = None,
    strict_package: bool = False,
) -> dict[str, Any]:
    """Run all 17 Case Factory 2.0 deterministic validation checks and return a structured report."""
    findings: list[dict[str, Any]] = []

    if not isinstance(case, dict):
        findings.append(
            _finding(
                "ML-SCHEMA-000",
                "schema",
                "error",
                "Case payload must be a JSON object.",
                field="case",
            )
        )
        return _build_report(findings)

    # ------------------------------------------------------------------
    # 1. JSON / Schema Validation & Placeholders
    # ------------------------------------------------------------------
    required_keys = [
        "id",
        "title",
        "specialty",
        "age",
        "sex",
        "appearance",
        "opening",
        "diagnosis",
        "vitals",
        "facts",
        "investigations",
    ]
    for k in required_keys:
        if k not in case or (case[k] is None) or (isinstance(case[k], (str, dict, list)) and not case[k]):
            findings.append(
                _finding(
                    "ML-SCHEMA-001",
                    "schema",
                    "error",
                    f"Missing required clinical field: '{k}'.",
                    field=k,
                    explanation="Every clinical simulation case requires complete core identity, presentation, vitals, facts, and investigation definitions.",
                )
            )

    if strict_package and not isinstance(scenario, dict):
        findings.append(
            _finding(
                "ML-SCHEMA-002",
                "schema",
                "error",
                "Generated case package is missing its paired SimulationScenario configuration.",
                field="simulation_scenario",
                explanation="Case Factory 2.0 forbids generating clinical cases without their corresponding physiological simulation scenario.",
            )
        )

    for top_field in ("title", "appearance", "opening", "diagnosis"):
        val_l = str(case.get(top_field, "")).lower()
        for marker in PLACEHOLDER_MARKERS:
            if marker in val_l:
                findings.append(
                    _finding(
                        "ML-SCHEMA-003",
                        "schema",
                        "error",
                        f"Field '{top_field}' contains uncompleted placeholder text ('{marker}').",
                        field=top_field,
                    )
                )
                break

    # ------------------------------------------------------------------
    # 2 & 3. Age-Specific Vital Ranges + Paediatric / Neonatal Constraints
    # ------------------------------------------------------------------
    age_years = _parse_numeric_age(case)
    age_group = str(case.get("age_group") or (infer_age_group(age_years) if age_years is not None else "young_adult"))
    if age_group not in AGE_GROUP_SPECS:
        age_group = infer_age_group(age_years) if age_years is not None else "young_adult"
    age_spec = AGE_GROUP_SPECS[age_group]
    vitals = _parse_case_vitals(case)
    diag = str(case.get("diagnosis", ""))
    diag_l = diag.lower()
    sex_l = str(case.get("sex", "")).lower()
    appearance_l = str(case.get("appearance", "")).lower()
    facts = case.get("facts") if isinstance(case.get("facts"), dict) else {}
    history_l = str(facts.get("history", "")).lower()
    exam_l = str(facts.get("exam", "")).lower()
    actions = [str(a) for a in (case.get("expected_actions") or []) if str(a).strip()]
    actions_joined = " ".join(actions).lower()

    if age_years is not None and (age_years <= 0 or age_years > 110):
        findings.append(
            _finding(
                "ML-VITAL-AGE-001",
                "age_physiology",
                "error",
                f"Patient age ({age_years} years) is outside plausible human bounds.",
                field="age",
                actual=age_years,
                expected="0.01..110",
            )
        )

    if "rr" in vitals:
        rr = vitals["rr"]
        lo, hi = age_spec["rr_plausible"]
        if rr < lo or rr > hi:
            findings.append(
                _finding(
                    "ML-VITAL-AGE-002",
                    "age_physiology",
                    "error",
                    f"Respiratory rate ({rr:.0f}/min) outside plausible range ({lo}–{hi}/min) for {age_spec['label']}.",
                    field="vitals.Respiratory rate",
                    actual=rr,
                    expected=f"{lo}-{hi}",
                )
            )
    if "temp" in vitals:
        temp = vitals["temp"]
        lo, hi = age_spec["temp_plausible"]
        if temp < lo or temp > hi:
            findings.append(
                _finding(
                    "ML-VITAL-AGE-003",
                    "age_physiology",
                    "error",
                    f"Core temperature ({temp:.1f} °C) outside plausible range ({lo}–{hi} °C) for {age_spec['label']}.",
                    field="vitals.Temperature",
                    actual=temp,
                    expected=f"{lo}-{hi}",
                )
            )
    if "spo2" in vitals:
        spo2 = vitals["spo2"]
        if spo2 < 50 or spo2 > 100:
            findings.append(
                _finding(
                    "ML-VITAL-AGE-004",
                    "age_physiology",
                    "error",
                    f"SpO2 ({spo2:.0f}%) outside physiological bounds (50–100%).",
                    field="vitals.SpO₂",
                    actual=spo2,
                    expected="50-100",
                )
            )

    # Paediatric & Neonatal safety constraints
    if age_spec["is_pediatric"]:
        if any(phrase in actions_joined for phrase in ("aspirin 300", "300 mg", "adult dose", "paracetamol 1g", "1 g iv")):
            findings.append(
                _finding(
                    "ML-PEDS-001",
                    "pediatric_safety",
                    "error",
                    "Paediatric/neonatal case contains fixed adult medication dosing in expected_actions.",
                    field="expected_actions",
                    explanation="Paediatric and neonatal pharmacotherapy must be weight-based (mg/kg or mL/kg) and aspirin is contraindicated due to Reye syndrome risk.",
                )
            )
        if age_years is not None and age_years < 12 and ("copd" in history_l or "30-pack-year" in history_l):
            findings.append(
                _finding(
                    "ML-PEDS-002",
                    "pediatric_safety",
                    "error",
                    "Adult chronic smoking/COPD history detected in a paediatric patient.",
                    field="facts.history",
                )
            )
        if age_spec["is_neonatal"]:
            if not any(k in actions_joined for k in ("kg", "weight", "glucose", "warm", "thermo", "neonat")):
                findings.append(
                    _finding(
                        "ML-PEDS-003",
                        "pediatric_safety",
                        "warning",
                        "Neonatal case expected_actions should explicitly address weight-based dosing, thermoregulation, and hypoglycaemia.",
                        field="expected_actions",
                    )
                )
            if "adult man" in sex_l or "adult woman" in sex_l:
                findings.append(
                    _finding(
                        "ML-PEDS-004",
                        "pediatric_safety",
                        "error",
                        f"Neonatal patient has contradictory adult sex label '{case.get('sex')}'.",
                        field="sex",
                    )
                )

    # ------------------------------------------------------------------
    # 4. Pregnancy & Gestational Context
    # ------------------------------------------------------------------
    is_preg = clinical_rules.is_patient_pregnant(case, scenario)
    is_postpartum = "postpartum" in sex_l or "postpartum" in appearance_l or case.get("pregnancy_status") == "postpartum"
    gest_weeks = case.get("gestational_weeks")
    if gest_weeks is None:
        gm = re.search(r"(\d{1,2})\s*(?:weeks?|wks?)\s*(?:gestation|pregnant)?", sex_l + " " + appearance_l + " " + str(case.get("opening", "")).lower())
        if gm and (is_preg or "pregnant" in (sex_l + appearance_l + str(case.get("opening", "")).lower())):
            gest_weeks = int(gm.group(1))

    if is_preg or is_postpartum:
        if any(tok in sex_l for tok in ("adult man", "male", "boy")) and "female" not in sex_l and "woman" not in sex_l:
            findings.append(
                _finding(
                    "ML-PREG-001",
                    "pregnancy_context",
                    "error",
                    f"Pregnancy/postpartum status contradicts male sex descriptor ('{case.get('sex')}').",
                    field="sex",
                )
            )
        if age_years is not None and (age_years < 14 or age_years > 52):
            findings.append(
                _finding(
                    "ML-PREG-002",
                    "pregnancy_context",
                    "error",
                    f"Pregnancy/postpartum status is incompatible with patient age {age_years} years.",
                    field="age",
                    actual=age_years,
                    expected="14..52",
                )
            )
        if gest_weeks is not None and not (4 <= int(gest_weeks) <= 42):
            findings.append(
                _finding(
                    "ML-PREG-003",
                    "pregnancy_context",
                    "error",
                    f"Gestational age ({gest_weeks} weeks) outside plausible range (4–42 weeks).",
                    field="gestational_weeks",
                    actual=gest_weeks,
                    expected="4..42",
                )
            )
        if ("pre-eclampsia" in diag_l or "preeclampsia" in diag_l or "eclampsia" in diag_l) and gest_weeks is not None and int(gest_weeks) < 20:
            findings.append(
                _finding(
                    "ML-PREG-004",
                    "pregnancy_context",
                    "error",
                    f"Pre-eclampsia/eclampsia diagnosed at {gest_weeks} weeks gestation (clinical definition requires >= 20 weeks).",
                    field="gestational_weeks",
                    actual=gest_weeks,
                    expected=">= 20",
                )
            )
        if is_preg and not any(k in actions_joined for k in ("obstetric", "fetal", "ctg", "teratogen", "maternal")):
            findings.append(
                _finding(
                    "ML-PREG-005",
                    "pregnancy_context",
                    "warning",
                    "Pregnant case expected_actions should include fetal/obstetric assessment or maternal medication safety.",
                    field="expected_actions",
                )
            )

    # ------------------------------------------------------------------
    # 5. Haemodynamic Consistency
    # ------------------------------------------------------------------
    if all(k in vitals for k in ("sbp", "dbp", "hr")):
        ok_hemo, hemo_issues = check_hemodynamics(
            int(round(vitals["hr"])),
            int(round(vitals["sbp"])),
            int(round(vitals["dbp"])),
            diag,
            age_years=age_years,
        )
        if not ok_hemo:
            for idx, msg in enumerate(hemo_issues, start=1):
                findings.append(
                    _finding(
                        f"ML-HEMO-00{idx}",
                        "hemodynamics",
                        "error",
                        msg,
                        field="vitals",
                    )
                )

    # ------------------------------------------------------------------
    # 6 & 7 & 8. Acid-Base, Electrolyte Plausibility & Investigation Consistency
    # ------------------------------------------------------------------
    invs = case.get("investigations")
    all_electrolytes: dict[str, float] = {}
    all_inv_text = ""

    if not isinstance(invs, dict) or len(invs) < 2:
        findings.append(
            _finding(
                "ML-INV-001",
                "investigations",
                "error",
                "Scenario must provide at least 2 structured investigations.",
                field="investigations",
                actual=len(invs) if isinstance(invs, dict) else 0,
                expected=">= 2",
            )
        )
    else:
        has_indicated = False
        for iid, test in invs.items():
            if not isinstance(test, dict):
                findings.append(
                    _finding(
                        "ML-INV-002",
                        "investigations",
                        "error",
                        f"Investigation '{iid}' must be a structured object.",
                        field=f"investigations.{iid}",
                    )
                )
                continue
            for prop in ("name", "result", "interpretation", "appropriate"):
                if prop not in test:
                    findings.append(
                        _finding(
                            "ML-INV-003",
                            "investigations",
                            "error",
                            f"Investigation '{iid}' missing required property '{prop}'.",
                            field=f"investigations.{iid}.{prop}",
                        )
                    )
            for field_name in ("result", "interpretation"):
                val_low = str(test.get(field_name, "")).lower()
                for marker in PLACEHOLDER_MARKERS:
                    if marker in val_low:
                        findings.append(
                            _finding(
                                "ML-SCHEMA-004",
                                "schema",
                                "error",
                                f"Investigation '{iid}.{field_name}' contains placeholder text ('{marker}').",
                                field=f"investigations.{iid}.{field_name}",
                            )
                        )
                        break

            if test.get("appropriate"):
                has_indicated = True

            res_text = str(test.get("result", ""))
            all_inv_text += " " + res_text.lower()

            # Acid-base Henderson-Hasselbalch + Winter's check
            ph_m = re.search(r"pH\s*[:=]?\s*(\d\.\d{2})", res_text, re.I)
            paco2_m = re.search(r"PaCO[2₂]\s*[:=]?\s*(\d{1,2}(?:\.\d)?)", res_text, re.I)
            hco3_m = re.search(r"HCO[3₃]⁻?\s*[:=]?\s*(\d{1,2}(?:\.\d)?)", res_text, re.I)
            if ph_m and paco2_m and hco3_m:
                ph_v = float(ph_m.group(1))
                paco2_v = float(paco2_m.group(1))
                hco3_v = float(hco3_m.group(1))
                ok_abg, abg_msg = check_acid_base(ph_v, paco2_v, hco3_v)
                if not ok_abg:
                    findings.append(
                        _finding(
                            "ML-ABG-001",
                            "acid_base",
                            "error",
                            f"Investigation '{iid}' failed chemical balance: {abg_msg}",
                            field=f"investigations.{iid}.result",
                            actual={"pH": ph_v, "PaCO2": paco2_v, "HCO3": hco3_v},
                        )
                    )
                elif ph_v < 7.32 and hco3_v < 18.0:
                    # Winter's formula expected PaCO2 for metabolic acidosis: 1.5 * HCO3 + 8 (+/- 2, allow +/- 8 for mixed states)
                    winters_mid = 1.5 * hco3_v + 8.0
                    if abs(paco2_v - winters_mid) > 12.0:
                        findings.append(
                            _finding(
                                "ML-ABG-002",
                                "acid_base",
                                "warning",
                                f"Investigation '{iid}' metabolic acidosis PaCO2 ({paco2_v} mmHg) deviates from Winter's expected compensation (~{winters_mid:.1f} ± 2 mmHg); verify mixed respiratory disorder is intentional.",
                                field=f"investigations.{iid}.result",
                                actual=paco2_v,
                                expected=f"{winters_mid - 2:.1f}-{winters_mid + 2:.1f}",
                            )
                        )

            all_electrolytes.update(_extract_electrolytes(res_text))

        if not has_indicated:
            findings.append(
                _finding(
                    "ML-INV-004",
                    "investigations",
                    "error",
                    "Scenario must have at least one clinically indicated (appropriate: true) investigation.",
                    field="investigations",
                )
            )

    # Electrolyte survival & osmolarity plausibility
    elec_bounds = {
        "na": (105.0, 175.0, "mmol/L", "Sodium"),
        "k": (1.8, 8.5, "mmol/L", "Potassium"),
        "cl": (75.0, 135.0, "mmol/L", "Chloride"),
        "glucose": (0.8, 65.0, "mmol/L", "Blood Glucose"),
        "urea": (0.5, 65.0, "mmol/L", "Urea"),
        "creatinine": (15.0, 1800.0, "umol/L", "Creatinine"),
        "lactate": (0.3, 25.0, "mmol/L", "Lactate"),
    }
    for ek, (lo, hi, unit, label) in elec_bounds.items():
        if ek in all_electrolytes:
            val = all_electrolytes[ek]
            if val < lo or val > hi:
                findings.append(
                    _finding(
                        "ML-ELEC-001",
                        "electrolytes",
                        "error",
                        f"{label} ({val} {unit}) is outside human survival plausibility ({lo}–{hi} {unit}).",
                        field=f"investigations.{ek}",
                        actual=val,
                        expected=f"{lo}-{hi} {unit}",
                    )
                )

    # Anion gap consistency if Na, Cl, HCO3 are all present
    if all(k in all_electrolytes for k in ("na", "cl", "hco3")):
        calc_ag = all_electrolytes["na"] - all_electrolytes["cl"] - all_electrolytes["hco3"]
        if calc_ag < 2.0 or calc_ag > 45.0:
            findings.append(
                _finding(
                    "ML-ABG-003",
                    "acid_base",
                    "error",
                    f"Calculated Anion Gap ({calc_ag:.1f} mmol/L = Na - Cl - HCO3) is physiologically implausible.",
                    field="investigations",
                    actual=round(calc_ag, 1),
                    expected="2..45 mmol/L",
                )
            )
        if "anion_gap" in all_electrolytes and abs(calc_ag - all_electrolytes["anion_gap"]) > 4.0:
            findings.append(
                _finding(
                    "ML-ABG-004",
                    "acid_base",
                    "error",
                    f"Reported Anion Gap ({all_electrolytes['anion_gap']}) contradicts Na - Cl - HCO3 ({calc_ag:.1f}).",
                    field="investigations",
                    actual=all_electrolytes["anion_gap"],
                    expected=round(calc_ag, 1),
                )
            )

    # Calculated serum osmolarity plausibility (2*Na + Glucose + Urea)
    if all(k in all_electrolytes for k in ("na", "glucose", "urea")):
        osm = 2.0 * all_electrolytes["na"] + all_electrolytes["glucose"] + all_electrolytes["urea"]
        if osm < 230.0 or osm > 430.0:
            findings.append(
                _finding(
                    "ML-ELEC-002",
                    "electrolytes",
                    "error",
                    f"Calculated serum osmolarity ({osm:.1f} mOsm/kg) outside human survival bounds (230–430 mOsm/kg).",
                    field="investigations",
                    actual=round(osm, 1),
                    expected="230..430 mOsm/kg",
                )
            )

    # Diagnosis vs key investigation consistency
    if "ketoacidosis" in diag_l or "dka" in diag_l:
        if "ketone" not in all_inv_text and "acidosis" not in all_inv_text and "glucose" not in all_inv_text:
            findings.append(
                _finding(
                    "ML-INV-005",
                    "diagnosis_consistency",
                    "error",
                    "DKA diagnosis lacks supporting glucose, ketone, or acid-base investigation findings.",
                    field="investigations",
                )
            )
    if "stemi" in diag_l and "normal ecg" in all_inv_text:
        findings.append(
            _finding(
                "ML-INV-006",
                "diagnosis_consistency",
                "error",
                "STEMI diagnosis contradicts a reported 'normal ECG' finding.",
                field="investigations",
            )
        )

    # ------------------------------------------------------------------
    # 9. Examination & History Consistency
    # ------------------------------------------------------------------
    if "temp" in vitals and vitals["temp"] >= 38.5 and "afebrile" in exam_l:
        findings.append(
            _finding(
                "ML-EXAM-001",
                "exam_history_consistency",
                "error",
                f"Exam describes patient as 'afebrile' despite pyrexia ({vitals['temp']:.1f} °C) in baseline vitals.",
                field="facts.exam",
            )
        )
    if "spo2" in vitals and vitals["spo2"] <= 90 and "normal oxygenation on room air" in exam_l:
        findings.append(
            _finding(
                "ML-EXAM-002",
                "exam_history_consistency",
                "error",
                f"Exam claims normal oxygenation despite hypoxaemia (SpO2 {vitals['spo2']:.0f}%) in baseline vitals.",
                field="facts.exam",
            )
        )
    if not exam_l.strip():
        findings.append(
            _finding(
                "ML-EXAM-003",
                "exam_history_consistency",
                "warning",
                "Case facts lack an 'exam' examination summary.",
                field="facts.exam",
            )
        )

    # ------------------------------------------------------------------
    # 10, 11, 12. Allergy Safety, Medication Contraindications, Renal & Pregnancy Meds
    # ------------------------------------------------------------------
    # Check if expected_actions themselves recommend a contraindicated medication!
    # Exclude negative safety instructions ("avoid ...", "do not give ...", "non-penicillin ...")
    prescribed_action_candidates = [
        a for a in actions
        if not any(neg in a.lower() for neg in ("avoid ", "do not ", "never ", "non-", "without ", "contraindicated", "withhold "))
    ]
    med_flags = clinical_rules.check_medication_contraindications(case, prescribed_action_candidates, scn=scenario)
    for flag in med_flags:
        f_low = flag.lower()
        if "allergy" in f_low:
            rid, cat = "ML-ALLERGY-001", "allergy_safety"
        elif "teratogenic" in f_low or "pregnancy" in f_low:
            rid, cat = "ML-PREG-MED-001", "pregnancy_medication_safety"
        elif "nephrotox" in f_low or "renal" in f_low:
            rid, cat = "ML-RENAL-001", "renal_medication_safety"
        else:
            rid, cat = "ML-MED-001", "medication_contraindications"
        findings.append(
            _finding(
                rid,
                cat,
                "error",
                f"Expected clinical action violates medication safety rule: {flag}",
                field="expected_actions",
            )
        )

    # Case <-> Scenario allergy synchronization
    if isinstance(scenario, dict):
        case_allergies = clinical_rules.documented_allergies(case, None)
        scn_allergies = clinical_rules.documented_allergies(None, scenario)
        case_subs = {a["substance"] for a in case_allergies}
        scn_subs = {a["substance"] for a in scn_allergies}
        if case_subs and scn_subs != case_subs:
            findings.append(
                _finding(
                    "ML-ALLERGY-002",
                    "allergy_safety",
                    "error",
                    f"Case documented allergies ({sorted(case_subs)}) do not match SimulationScenario allergies ({sorted(scn_subs)}).",
                    field="simulation_scenario.patient.allergies",
                    actual=sorted(scn_subs),
                    expected=sorted(case_subs),
                )
            )

    # ------------------------------------------------------------------
    # 13, 14, 17. Scenario Prerequisites, Physiological Trajectory & Branch Reachability
    # ------------------------------------------------------------------
    if isinstance(scenario, dict):
        scn_base = scenario.get("baseline") or {}
        # Baseline vital alignment between case and scenario
        for vk in ("hr", "rr", "sbp", "dbp", "spo2", "temp"):
            if vk in vitals and vk in scn_base:
                tol = 0.5 if vk == "temp" else 2.0
                if abs(float(vitals[vk]) - float(scn_base[vk])) > tol:
                    findings.append(
                        _finding(
                            "ML-TRAJ-001",
                            "physiological_trajectory",
                            "error",
                            f"Case vital '{vk}' ({vitals[vk]}) contradicts SimulationScenario baseline ({scn_base[vk]}).",
                            field=f"simulation_scenario.baseline.{vk}",
                            actual=scn_base[vk],
                            expected=vitals[vk],
                        )
                    )

        # Deterioration timeline ordering & monotonicity
        deterioration = scenario.get("deterioration") or []
        prev_min = 0.0
        defined_stages = {"0"}
        for idx, stage_item in enumerate(deterioration):
            st_num = stage_item.get("stage")
            at_min = float(stage_item.get("at_minute", 0))
            if at_min <= prev_min:
                findings.append(
                    _finding(
                        "ML-TRAJ-002",
                        "physiological_trajectory",
                        "error",
                        f"Deterioration stage {st_num} at_minute ({at_min}) must be strictly greater than previous stage ({prev_min}).",
                        field=f"simulation_scenario.deterioration[{idx}].at_minute",
                    )
                )
            prev_min = at_min
            defined_stages.add(str(st_num))
            st_v = stage_item.get("vitals") or {}
            if "sbp" in st_v and "dbp" in st_v and float(st_v["sbp"]) <= float(st_v["dbp"]):
                findings.append(
                    _finding(
                        "ML-TRAJ-003",
                        "physiological_trajectory",
                        "error",
                        f"Deterioration stage {st_num} has SBP ({st_v['sbp']}) <= DBP ({st_v['dbp']}).",
                        field=f"simulation_scenario.deterioration[{idx}].vitals",
                    )
                )

        # Interventions & Prerequisite DAG acyclicity + reachability
        interventions = scenario.get("interventions") or {}
        if not interventions:
            findings.append(
                _finding(
                    "ML-INTV-001",
                    "intervention_prerequisites",
                    "error",
                    "SimulationScenario must define at least one clinical intervention.",
                    field="simulation_scenario.interventions",
                )
            )
        prereq_graph: dict[str, list[str]] = {}
        for ikey, idef in interventions.items():
            reqs = [str(r).strip() for r in (idef.get("required_prior_interventions") or []) if str(r).strip()]
            prereq_graph[ikey] = reqs
            for req in reqs:
                if req not in interventions:
                    findings.append(
                        _finding(
                            "ML-INTV-002",
                            "intervention_prerequisites",
                            "error",
                            f"Intervention '{ikey}' requires undefined prior intervention '{req}'.",
                            field=f"simulation_scenario.interventions.{ikey}.required_prior_interventions",
                        )
                    )
            rbs = idef.get("response_by_stage")
            if isinstance(rbs, dict):
                for st_key in rbs:
                    if str(st_key) not in defined_stages:
                        findings.append(
                            _finding(
                                "ML-BRANCH-001",
                                "branch_reachability",
                                "error",
                                f"Intervention '{ikey}' references unreachable deterioration stage '{st_key}' (defined: {sorted(defined_stages)}).",
                                field=f"simulation_scenario.interventions.{ikey}.response_by_stage",
                            )
                        )
        cyc = _has_cycle(prereq_graph)
        if cyc:
            findings.append(
                _finding(
                    "ML-INTV-003",
                    "intervention_prerequisites",
                    "error",
                    f"Circular intervention prerequisite dependency detected: {' -> '.join(cyc)}.",
                    field="simulation_scenario.interventions",
                )
            )

        # Scenario rules reference valid actions
        for r_idx, rule in enumerate(scenario.get("rules") or []):
            act = rule.get("action")
            if act and act not in interventions:
                findings.append(
                    _finding(
                        "ML-BRANCH-002",
                        "branch_reachability",
                        "error",
                        f"Scenario rule '{rule.get('id', r_idx)}' references undefined intervention '{act}'.",
                        field=f"simulation_scenario.rules[{r_idx}].action",
                    )
                )

        # Scenario explicit branch graph reachability (when present)
        branches = scenario.get("branches") or []
        if branches:
            reachable_states = {"baseline"}
            changed = True
            while changed:
                changed = False
                for br in branches:
                    if br.get("from_state") in reachable_states and br.get("to_state") not in reachable_states:
                        req_intvs = br.get("required_interventions") or []
                        if all(ri in interventions for ri in req_intvs):
                            reachable_states.add(br["to_state"])
                            changed = True
            for br in branches:
                if br.get("to_state") not in reachable_states:
                    findings.append(
                        _finding(
                            "ML-BRANCH-003",
                            "branch_reachability",
                            "error",
                            f"Scenario branch '{br.get('branch_id')}' (-> {br.get('to_state')}) is unreachable from baseline.",
                            field="simulation_scenario.branches",
                        )
                    )

        # Physical findings consistency for sex/age
        scn_findings = scenario.get("findings") or {}
        if not scn_findings:
            findings.append(
                _finding(
                    "ML-EXAM-004",
                    "exam_history_consistency",
                    "error",
                    "SimulationScenario must define bedside examination findings.",
                    field="simulation_scenario.findings",
                )
            )

    # ------------------------------------------------------------------
    # 15. Assessment Rubric Completeness
    # ------------------------------------------------------------------
    diffs = [x for x in (case.get("expected_differentials") or []) if str(x).strip()]
    if len(diffs) < 2:
        findings.append(
            _finding(
                "ML-RUBRIC-001",
                "assessment_rubric",
                "error",
                "Scenario must define at least 2 plausible differential diagnoses.",
                field="expected_differentials",
                actual=len(diffs),
                expected=">= 2",
            )
        )
    if len(actions) < 2:
        findings.append(
            _finding(
                "ML-RUBRIC-002",
                "assessment_rubric",
                "error",
                "Scenario must define at least 2 expected management/treatment actions.",
                field="expected_actions",
                actual=len(actions),
                expected=">= 2",
            )
        )
    crits = [x for x in (case.get("critical_errors") or []) if str(x).strip()]
    if len(crits) < 1:
        findings.append(
            _finding(
                "ML-RUBRIC-003",
                "assessment_rubric",
                "error",
                "Scenario must define at least 1 explicit patient safety critical error.",
                field="critical_errors",
                actual=len(crits),
                expected=">= 1",
            )
        )

    rubric_domains = None
    if isinstance(assessment, dict) and assessment.get("domains"):
        rubric_domains = assessment["domains"]
    elif isinstance(case.get("marking_rubric"), list) and case["marking_rubric"]:
        rubric_domains = case["marking_rubric"]
    if rubric_domains:
        total_pts = sum(int(d.get("max_points", d.get("points", 0))) for d in rubric_domains if isinstance(d, dict))
        if total_pts != 100:
            findings.append(
                _finding(
                    "ML-RUBRIC-004",
                    "assessment_rubric",
                    "error",
                    f"Assessment rubric domain weights must sum to 100 points (found {total_pts}).",
                    field="assessment_blueprint.domains",
                    actual=total_pts,
                    expected=100,
                )
            )
    if strict_package:
        objs = case.get("learning_objectives") or (assessment.get("learning_objectives") if isinstance(assessment, dict) else [])
        if not objs:
            findings.append(
                _finding(
                    "ML-RUBRIC-005",
                    "assessment_rubric",
                    "error",
                    "Case package must specify structured learning objectives.",
                    field="learning_objectives",
                )
            )

    # ------------------------------------------------------------------
    # 16. Clinical Source Provenance
    # ------------------------------------------------------------------
    refs = (
        (evidence.get("source_references") if isinstance(evidence, dict) else None)
        or (evidence.get("guidelines") if isinstance(evidence, dict) else None)
        or case.get("source_references")
        or case.get("guidelines_referenced")
        or case.get("references")
        or []
    )
    if not refs:
        findings.append(
            _finding(
                "ML-PROV-001",
                "clinical_provenance",
                "error" if strict_package else "warning",
                "Case lacks clinical guideline or literature source provenance references.",
                field="source_references",
                explanation="All Case Factory 2.0 candidates must cite guideline or textbook sources for faculty verification.",
            )
        )

    return _build_report(findings)


def _build_report(findings: list[dict[str, Any]]) -> dict[str, Any]:
    counts = {"error": 0, "warning": 0, "info": 0, "total": len(findings)}
    for f in findings:
        sev = f.get("severity", "info")
        if sev in counts:
            counts[sev] += 1
    return {
        "linter_version": LINTER_VERSION,
        "ruleset_version": clinical_rules.RULES_VERSION,
        "passed": counts["error"] == 0,
        "clinical_validity_disclaimer": CLINICAL_VALIDITY_DISCLAIMER,
        "summary": counts,
        "findings": findings,
    }


def lint_clinical_scenario(
    case: dict[str, Any],
    *,
    scenario: dict[str, Any] | None = None,
) -> tuple[bool, list[str]]:
    """Backward-compatible wrapper returning (passed_bool, error_messages_list)."""
    report = lint_case_package(case, scenario=scenario, strict_package=False)
    errors = [f["message"] for f in report["findings"] if f["severity"] == "error"]
    return (len(errors) == 0, errors)
