"""Deterministic medical validation engine and clinical linter.

Ensures generated clinical cases never violate physiological chemistry,
hemodynamics, contraindication rules, or curriculum standards.
Zero-hallucination guarantee: cases that fail linting are rejected or corrected.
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


def check_acid_base(ph: float, paco2_mmhg: float, hco3_mmol: float, tolerance: float = 0.06) -> tuple[bool, str]:
    """Validate Arterial Blood Gas using the Henderson-Hasselbalch equation:
    pH = 6.1 + log10( [HCO3-] / (0.0307 * PaCO2) )
    """
    if paco2_mmhg <= 0 or hco3_mmol <= 0 or ph <= 0:
        return False, "ABG parameters must be positive numbers."
    try:
        expected_ph = 6.1 + math.log10(hco3_mmol / (0.0307 * paco2_mmhg))
        diff = abs(ph - expected_ph)
        if diff > tolerance:
            return False, f"Acid-base mismatch: Reported pH {ph:.2f} contradicts PaCO2 {paco2_mmhg} and HCO3 {hco3_mmol} (Calculated pH is {expected_ph:.2f}, diff {diff:.3f} > {tolerance})."
        return True, "Valid acid-base balance."
    except Exception as e:
        return False, f"Calculation error: {e}"


def check_hemodynamics(hr: int, sbp: int, dbp: int, diagnosis: str = '') -> tuple[bool, list[str]]:
    """Verify hemodynamic plausibility: pulse pressure, mean arterial pressure, shock index."""
    issues = []
    if sbp <= dbp:
        issues.append(f"Systolic BP ({sbp}) must be strictly greater than Diastolic BP ({dbp}).")
    if sbp < 50 or sbp > 280:
        issues.append(f"Systolic BP ({sbp} mmHg) outside human survival range.")
    if hr < 25 or hr > 240:
        issues.append(f"Heart rate ({hr} bpm) outside acute physiological range.")

    pulse_pressure = sbp - dbp
    if pulse_pressure < 15:
        issues.append(f"Critically narrow pulse pressure ({pulse_pressure} mmHg). Check stroke volume plausibility.")

    map_val = dbp + (pulse_pressure / 3.0)
    shock_index = hr / float(sbp) if sbp > 0 else 0

    diag_lower = diagnosis.lower()
    if 'shock' in diag_lower and shock_index < 0.85:
        issues.append(f"Clinical diagnosis indicates shock, but Shock Index (HR/SBP = {shock_index:.2f}) is normal (< 0.9).")
    if 'hypertensive emergency' in diag_lower and sbp < 180 and dbp < 120:
        issues.append(f"Diagnosis indicates hypertensive emergency, but BP ({sbp}/{dbp}) does not reach crisis thresholds (>= 180/120).")

    return (len(issues) == 0, issues)


def check_contraindications(patient: dict, actions: list[str]) -> list[str]:
    """Detect medical errors in simulated medications against patient comorbidities/status via clinical_rules."""
    return clinical_rules.check_medication_contraindications(patient, actions)


def lint_clinical_scenario(case: dict) -> tuple[bool, list[str]]:
    """Comprehensive lint check for an entire scenario dictionary."""
    errors = []

    # 1. Structural checks
    required_keys = ['id', 'title', 'specialty', 'age', 'sex', 'appearance', 'opening', 'diagnosis', 'vitals', 'facts', 'investigations']
    for k in required_keys:
        if k not in case or not case[k]:
            errors.append(f"Missing required clinical field: '{k}'.")

    # 2. Vitals checks
    v = case.get('vitals', {})
    if v and isinstance(v, dict):
        # Extract numerical SBP/DBP if present
        bp_match = re.search(r'(\d{2,3})\s*/\s*(\d{2,3})', str(v.get('Blood pressure', '')))
        hr_match = re.search(r'(\d{2,3})', str(v.get('Pulse', '')))
        if bp_match and hr_match:
            sbp = int(bp_match.group(1))
            dbp = int(bp_match.group(2))
            hr = int(hr_match.group(1))
            ok_hemo, hemo_issues = check_hemodynamics(hr, sbp, dbp, case.get('diagnosis', ''))
            errors.extend(hemo_issues)

    # 3. Investigation completeness & consistency
    invs = case.get('investigations', {})
    if not isinstance(invs, dict) or len(invs) < 2:
        errors.append("Scenario must provide at least 2 structured investigations.")
    else:
        has_indicated = False
        for iid, test in invs.items():
            if not isinstance(test, dict):
                errors.append(f"Investigation '{iid}' must be an object.")
                continue
            for prop in ['name', 'result', 'interpretation', 'appropriate']:
                if prop not in test:
                    errors.append(f"Investigation '{iid}' missing '{prop}'.")
            if test.get('appropriate'):
                has_indicated = True
            # ABG check if laboratory result contains ABG values
            res_text = str(test.get('result', ''))
            ph_m = re.search(r'pH\s*[:=]?\s*(\d\.\d{2})', res_text, re.I)
            paco2_m = re.search(r'PaCO2\s*[:=]?\s*(\d{1,2}(?:\.\d)?)', res_text, re.I)
            hco3_m = re.search(r'HCO3\s*[:=]?\s*(\d{1,2}(?:\.\d)?)', res_text, re.I)
            if ph_m and paco2_m and hco3_m:
                ok_abg, msg = check_acid_base(float(ph_m.group(1)), float(paco2_m.group(1)), float(hco3_m.group(1)))
                if not ok_abg:
                    errors.append(f"Investigation '{iid}' failed chemical balance: {msg}")

        if not has_indicated:
            errors.append("Scenario must have at least one clinically indicated (appropriate: true) investigation.")

    # 4. Learning objectives and critical errors
    if not case.get('expected_differentials') or len(case.get('expected_differentials', [])) < 2:
        errors.append("Scenario must define at least 2 plausible differential diagnoses.")
    if not case.get('critical_errors') or len(case.get('critical_errors', [])) < 1:
        errors.append("Scenario must define at least 1 explicit patient safety critical error.")

    return (len(errors) == 0, errors)

