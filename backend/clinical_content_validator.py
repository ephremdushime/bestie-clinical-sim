"""WP-07 Clinical-Content & Scenario Validation Pipeline.

Validates every clinical case, paired physiological scenario, medication safety
rule set, and deterministic patient dialogue against WP-07 clinical governance
requirements:
  - Required per-case clinical metadata & provenance fields
  - Honest faculty approval status gating (automated validation != clinical certification)
  - Contradiction-free scenario review_status governance
  - Full deterministic medical linter checks (age, sex, pregnancy, haemodynamics,
    allergies, contraindications, vitals alignment, trajectory)
  - Automated patient-dialogue consistency verification across age, gestation weeks,
    parity, patient identity, medication history, allergies, and paediatric/pregnancy safety
  - Clinical intervention physiological plausibility & medication contraindication verification
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Callable

import clinical_rules
import hospital_workflows
import patient_engine
import simulation
from generator.medical_linter import lint_case_package

VALIDATOR_VERSION = "1.0.0"

VALIDATION_DISCLAIMER = (
    "Automated clinical-content validation checks schema completeness, mathematical/physiological "
    "plausibility, medication safety rules, and deterministic dialogue consistency only. "
    "Passing automated validation does NOT certify clinical validity and NEVER replaces "
    "documented review and approval by qualified clinical faculty."
)

ALLOWED_APPROVAL_STATUSES = {
    "draft",
    "pending_faculty_review",
    "clinical_review",
    "faculty_approved",
    "retired",
}

CLINICAL_REVIEW_PRIORITY_INVENTORY: dict[str, str] = {
    "respiratory-severe-001": "very_high",
    "pregnancy-001": "very_high",
    "pph-001": "very_high",
    "dka-001": "very_high",
    "acs-stemi-001": "very_high",
    "sepsis-urosepsis-001": "very_high",
    "peds-dehydration-001": "very_high",
    "malaria-001": "high",
    "trauma-001": "high",
    "burn-001": "high",
    "surgical-abdomen-001": "high",
    "pediatric-001": "high",
}

_WORD_NUMBERS: dict[str, int] = {
    "twenty": 20,
    "twenty-one": 21, "twenty one": 21,
    "twenty-two": 22, "twenty two": 22,
    "twenty-three": 23, "twenty three": 23,
    "twenty-four": 24, "twenty four": 24,
    "twenty-five": 25, "twenty five": 25,
    "twenty-six": 26, "twenty six": 26,
    "twenty-seven": 27, "twenty seven": 27,
    "twenty-eight": 28, "twenty eight": 28,
    "twenty-nine": 29, "twenty nine": 29,
    "thirty": 30,
    "thirty-one": 31, "thirty one": 31,
    "thirty-two": 32, "thirty two": 32,
    "thirty-three": 33, "thirty three": 33,
    "thirty-four": 34, "thirty four": 34,
    "thirty-five": 35, "thirty five": 35,
    "thirty-six": 36, "thirty six": 36,
    "thirty-seven": 37, "thirty seven": 37,
    "thirty-eight": 38, "thirty eight": 38,
    "thirty-nine": 39, "thirty nine": 39,
    "forty": 40,
    "forty-one": 41, "forty one": 41,
    "forty-two": 42, "forty two": 42,
}


def _issue(rule_id: str, severity: str, message: str, *, field: str = "") -> dict[str, Any]:
    return {"rule_id": rule_id, "severity": severity, "field": field, "message": message}


def extract_gestation_weeks(text: str) -> set[int]:
    """Extract numeric and English-word gestational ages in weeks from clinical or dialogue text."""
    if not text:
        return set()
    low = text.lower()
    weeks: set[int] = set()
    for m in re.finditer(r"\b(\d{1,2})\s*(?:-|\s)?(?:weeks?|wks?|w)\s*(?:pregnant|gestation|ga)?\b", low):
        val = int(m.group(1))
        if 4 <= val <= 44:
            # Ensure context is pregnancy/gestation when shorthand 'w' is used
            span_ctx = low[max(0, m.start() - 25):min(len(low), m.end() + 25)]
            if "week" in m.group(0) or "wk" in m.group(0) or "pregnan" in span_ctx or "gestat" in span_ctx:
                weeks.add(val)
    for phrase, num in _WORD_NUMBERS.items():
        if re.search(rf"\b{re.escape(phrase)}\s+weeks?\b", low):
            weeks.add(num)
    return weeks


def _is_pediatric_case(case: dict[str, Any]) -> bool:
    age = case.get("age")
    sex = str(case.get("sex") or "").lower()
    return (isinstance(age, (int, float)) and age < 18) or "child" in sex or "infant" in sex


def _is_pregnant_or_postpartum(case: dict[str, Any]) -> bool:
    sex = str(case.get("sex") or "").lower()
    cid = str(case.get("id") or "").lower()
    return "pregnant" in sex or "postpartum" in sex or cid in ("pregnancy-001", "pph-001")


def check_dialogue_consistency(
    case: dict[str, Any],
    scenario: dict[str, Any] | None = None,
    *,
    reply_fn: Callable[[dict[str, Any], str], str] | None = None,
) -> list[dict[str, Any]]:
    """Verify deterministic patient dialogue agrees with structured case demographics, gestation, history, and safety."""
    issues: list[dict[str, Any]] = []
    cid = str(case.get("id") or "")
    facts = case.get("facts") or {}
    structured_text = " ".join(
        str(x)
        for x in (
            case.get("sex", ""),
            case.get("opening", ""),
            facts.get("onset", ""),
            facts.get("symptoms", ""),
            facts.get("history", ""),
            facts.get("risk", ""),
        )
    )
    expected_weeks = extract_gestation_weeks(structured_text)
    expected_age = case.get("age")

    prompts = {
        "identity": "What is your name?",
        "age": "How old are you?",
        "onset": "When did your symptoms start?",
        "past_medical_history": "Tell me about your past medical history and pregnancy history.",
        "medications": "What medicines or tablets have you taken today?",
        "allergies": "Do you have any allergies to medications?",
        "alcohol": "Do you drink alcohol?",
        "smoking": "Do you smoke cigarettes?",
        "fever_rigors": "Have you had fever or chills?",
        "direct_diagnosis": "What is your exact medical diagnosis?",
    }

    engines: list[tuple[str, Callable[[str], str]]] = [
        ("patient_engine", lambda q: str(patient_engine.generate_case_grounded_reply(case, q).get("reply", "")))
    ]
    if reply_fn is not None:
        engines.append(("main.patient_reply", lambda q: str(reply_fn(case, q))))

    # Check unified patient name across case JSON, patient_engine, and hospital_workflows
    if cid in hospital_workflows.DEFAULT_PATIENT_PROFILES:
        hw_name = hospital_workflows.DEFAULT_PATIENT_PROFILES[cid]["full_name"].split(" (")[0].strip()
        pe_name = (patient_engine.PATIENT_IDENTITIES.get(cid) or {}).get("name", "").strip()
        case_name = str(case.get("patient_name") or "").strip()
        if pe_name and pe_name != hw_name:
            issues.append(
                _issue(
                    "VAL-DLG-004",
                    "error",
                    f"Patient identity mismatch for '{cid}': patient_engine has '{pe_name}' while hospital_workflows has '{hw_name}'.",
                    field="patient_name",
                )
            )
        if case_name and case_name != hw_name:
            issues.append(
                _issue(
                    "VAL-DLG-004",
                    "error",
                    f"Patient identity mismatch for '{cid}': case.patient_name is '{case_name}' while hospital_workflows has '{hw_name}'.",
                    field="patient_name",
                )
            )

    history_lower = str(facts.get("history") or "").lower()
    allergies = clinical_rules.documented_allergies(case, scenario)
    allergy_substances = [str(a.get("substance", "")).lower() for a in allergies if isinstance(a, dict) and a.get("substance")]

    for eng_name, fn in engines:
        replies = {k: fn(q) for k, q in prompts.items()}

        # 1. Gestation week consistency across EVERY reply
        if expected_weeks:
            for intent_key, text in replies.items():
                found_weeks = extract_gestation_weeks(text)
                mismatched = found_weeks - expected_weeks
                if mismatched:
                    issues.append(
                        _issue(
                            "VAL-DLG-001",
                            "error",
                            f"{eng_name} ({intent_key}) stated gestation {sorted(mismatched)} weeks, "
                            f"contradicting case gestation {sorted(expected_weeks)} weeks: {text!r}",
                            field=f"dialogue.{intent_key}",
                        )
                    )

        # 2. Pregnancy parity consistency
        if "second pregnancy" in history_lower:
            pmh_low = replies["past_medical_history"].lower()
            if "in my first pregnancy" in pmh_low and "second" not in pmh_low:
                issues.append(
                    _issue(
                        "VAL-DLG-002",
                        "error",
                        f"{eng_name} (past_medical_history) contradicted case parity ('second pregnancy'): {replies['past_medical_history']!r}",
                        field="dialogue.past_medical_history",
                    )
                )

        # 3. Age consistency
        if isinstance(expected_age, (int, float)) and not _is_pediatric_case(case):
            age_reply = replies["age"]
            if str(int(expected_age)) not in age_reply:
                issues.append(
                    _issue(
                        "VAL-DLG-003",
                        "error",
                        f"{eng_name} (age) did not match structured age {expected_age}: {age_reply!r}",
                        field="dialogue.age",
                    )
                )

        # 4. Paediatric / pregnancy alcohol & smoking plausibility
        if _is_pediatric_case(case):
            if any(k in replies["alcohol"].lower() for k in ("occasionally", "occasional beer", "on weekends")):
                issues.append(
                    _issue(
                        "VAL-DLG-005",
                        "error",
                        f"{eng_name} (alcohol) gave an adult drinking response for paediatric case '{cid}': {replies['alcohol']!r}",
                        field="dialogue.alcohol",
                    )
                )
        if _is_pregnant_or_postpartum(case):
            if any(k in replies["alcohol"].lower() for k in ("occasionally", "occasional beer", "on weekends")):
                issues.append(
                    _issue(
                        "VAL-DLG-005",
                        "error",
                        f"{eng_name} (alcohol) claimed alcohol consumption for pregnant/postpartum case '{cid}': {replies['alcohol']!r}",
                        field="dialogue.alcohol",
                    )
                )

        # 5. Medication history consistency
        if "not taken any medicines" in history_lower:
            med_low = replies["medications"].lower()
            if "took paracetamol" in med_low or "took two paracetamol" in med_low:
                issues.append(
                    _issue(
                        "VAL-DLG-006",
                        "error",
                        f"{eng_name} (medications) claimed medication intake contradicting case history ('not taken any medicines'): {replies['medications']!r}",
                        field="dialogue.medications",
                    )
                )

        # 6. Allergy disclosure consistency
        allergy_low = replies["allergies"].lower()
        for sub in allergy_substances:
            if sub not in allergy_low:
                issues.append(
                    _issue(
                        "VAL-DLG-007",
                        "error",
                        f"{eng_name} (allergies) omitted documented allergy '{sub}': {replies['allergies']!r}",
                        field="dialogue.allergies",
                    )
                )

        # 7. Hidden diagnosis protection
        diag = str(case.get("diagnosis") or "").strip().lower()
        if diag and len(diag) >= 12 and diag in replies["direct_diagnosis"].lower():
            issues.append(
                _issue(
                    "VAL-DLG-008",
                    "error",
                    f"{eng_name} (direct_diagnosis) leaked hidden diagnosis in reply.",
                    field="dialogue.direct_diagnosis",
                )
            )

    return issues


def check_intervention_and_medication_safety(
    case: dict[str, Any],
    scenario: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Verify clinical interventions yield plausible physiological states and contraindicated drugs are blocked."""
    issues: list[dict[str, Any]] = []
    scn = scenario or simulation.resolve_scenario(str(case.get("id") or ""), case)

    if scn and isinstance(scn.get("interventions"), dict):
        base_st = simulation.replay(scn, [])
        base_cur = simulation.current_state(scn, base_st)
        base_vitals = base_cur.get("vitals") or {}

        for key in scn["interventions"]:
            st = simulation.replay(scn, [{"type": "sim_intervene", "key": key}])
            after_cur = simulation.current_state(scn, st)
            v = after_cur.get("vitals") or {}
            spo2 = v.get("spo2")
            hr = v.get("hr")
            sbp = v.get("sbp")
            dbp = v.get("dbp")
            temp = v.get("temp")

            if spo2 is not None and not (40 <= float(spo2) <= 100):
                issues.append(_issue("VAL-PHYS-001", "error", f"Intervention '{key}' produced implausible SpO2 ({spo2}%).", field=f"interventions.{key}"))
            if hr is not None and not (25 <= float(hr) <= 240):
                issues.append(_issue("VAL-PHYS-001", "error", f"Intervention '{key}' produced implausible HR ({hr}/min).", field=f"interventions.{key}"))
            if sbp is not None and dbp is not None and float(sbp) <= float(dbp):
                issues.append(_issue("VAL-PHYS-001", "error", f"Intervention '{key}' produced SBP ({sbp}) <= DBP ({dbp}).", field=f"interventions.{key}"))
            if temp is not None and not (30.0 <= float(temp) <= 43.0):
                issues.append(_issue("VAL-PHYS-001", "error", f"Intervention '{key}' produced implausible temperature ({temp} C).", field=f"interventions.{key}"))

            if key == "oxygen" and base_vitals.get("spo2") is not None and float(base_vitals["spo2"]) < 92:
                if spo2 is None or float(spo2) <= float(base_vitals["spo2"]):
                    issues.append(
                        _issue(
                            "VAL-PHYS-002",
                            "error",
                            f"Oxygen intervention failed to improve hypoxaemic baseline SpO2 ({base_vitals['spo2']}% -> {spo2}%).",
                            field="interventions.oxygen",
                        )
                    )

    # Verify documented contraindications trigger clinical_rules safety holds
    allergies = clinical_rules.documented_allergies(case, scn)
    if any("penicillin" in str(a.get("substance", "")).lower() for a in allergies):
        flags = clinical_rules.check_medication_contraindications(case, ["amoxicillin 1g IV"], scn=scn)
        if not flags:
            issues.append(
                _issue(
                    "VAL-MED-001",
                    "error",
                    "Penicillin-allergic case did not trigger contraindication block for amoxicillin.",
                    field="medication_safety_rules",
                )
            )
    if clinical_rules.is_patient_pregnant(case, scn):
        flags = clinical_rules.check_medication_contraindications(case, ["enalapril 10mg PO"], scn=scn)
        if not flags:
            issues.append(
                _issue(
                    "VAL-MED-002",
                    "error",
                    "Pregnancy case did not trigger teratogenicity block for ACE inhibitor (enalapril).",
                    field="medication_safety_rules",
                )
            )
    if clinical_rules.has_renal_impairment(case, scn):
        flags = clinical_rules.check_medication_contraindications(case, ["ibuprofen 400mg PO"], scn=scn)
        if not flags:
            issues.append(
                _issue(
                    "VAL-MED-003",
                    "error",
                    "Renal-impairment case did not trigger nephrotoxicity block for NSAID (ibuprofen).",
                    field="medication_safety_rules",
                )
            )

    return issues


def validate_clinical_case(
    case: dict[str, Any],
    scenario: dict[str, Any] | None = None,
    *,
    require_faculty_approval: bool = False,
    reply_fn: Callable[[dict[str, Any], str], str] | None = None,
) -> dict[str, Any]:
    """Run the full WP-07 clinical-content validation pipeline on a single case + scenario."""
    issues: list[dict[str, Any]] = []
    cid = str(case.get("id") or "").strip()

    # 1. Required WP-07 metadata fields
    if not cid:
        issues.append(_issue("VAL-META-001", "error", "Unique case ID ('id') is required.", field="id"))
    if not str(case.get("version") or "").strip():
        issues.append(_issue("VAL-META-002", "error", "Case version ('version') is required.", field="version"))
    if not str(case.get("clinical_author") or "").strip():
        issues.append(_issue("VAL-META-003", "error", "Clinical author ('clinical_author') is required.", field="clinical_author"))
    if "reviewing_clinician" not in case:
        issues.append(_issue("VAL-META-004", "error", "Field 'reviewing_clinician' must be explicitly present (null if awaiting review).", field="reviewing_clinician"))
    if "review_date" not in case:
        issues.append(_issue("VAL-META-005", "error", "Field 'review_date' must be explicitly present (null if awaiting review).", field="review_date"))
    if not isinstance(case.get("reference_guidelines"), list) or not case["reference_guidelines"]:
        issues.append(_issue("VAL-META-006", "error", "Reference clinical guidelines ('reference_guidelines') are required.", field="reference_guidelines"))
    if not str(case.get("level") or "").strip():
        issues.append(_issue("VAL-META-007", "error", "Intended learner level ('level') is required.", field="level"))
    if not isinstance(case.get("learning_objectives"), list) or not case["learning_objectives"]:
        issues.append(_issue("VAL-META-008", "error", "Learning objectives ('learning_objectives') are required.", field="learning_objectives"))
    if not isinstance(case.get("expected_findings"), list) or not case["expected_findings"]:
        issues.append(_issue("VAL-META-009", "error", "Expected clinical findings ('expected_findings') are required.", field="expected_findings"))
    if not isinstance(case.get("expected_actions"), list) or not case["expected_actions"]:
        issues.append(_issue("VAL-META-010", "error", "Expected actions ('expected_actions') are required.", field="expected_actions"))
    if not isinstance(case.get("critical_errors"), list) or not case["critical_errors"]:
        issues.append(_issue("VAL-META-011", "error", "Clinically justified critical errors ('critical_errors') are required.", field="critical_errors"))
    if not isinstance(case.get("medication_safety_rules"), dict):
        issues.append(_issue("VAL-META-012", "error", "Medication safety rules ('medication_safety_rules') must be defined.", field="medication_safety_rules"))

    investigations = case.get("investigations")
    if not isinstance(investigations, dict) or not investigations:
        issues.append(_issue("VAL-META-013", "error", "Structured investigations with interpretations are required.", field="investigations"))
    else:
        for inv_id, inv in investigations.items():
            if not isinstance(inv, dict) or not str(inv.get("interpretation") or "").strip():
                issues.append(
                    _issue("VAL-META-013", "error", f"Investigation '{inv_id}' is missing clinical interpretation.", field=f"investigations.{inv_id}")
                )

    # 2. Approval status & separation-of-duties honesty gate
    approval_status = str(case.get("approval_status") or "").strip()
    if approval_status not in ALLOWED_APPROVAL_STATUSES:
        issues.append(
            _issue(
                "VAL-GOV-001",
                "error",
                f"Invalid or missing 'approval_status' ({approval_status!r}); must be one of {sorted(ALLOWED_APPROVAL_STATUSES)}.",
                field="approval_status",
            )
        )
    reviewer = str(case.get("reviewing_clinician") or "").strip()
    review_date = str(case.get("review_date") or "").strip()
    author = str(case.get("clinical_author") or "").strip()
    if approval_status == "faculty_approved":
        if not reviewer or not review_date:
            issues.append(
                _issue(
                    "VAL-GOV-001",
                    "error",
                    "Case marked 'faculty_approved' must specify non-empty 'reviewing_clinician' and ISO 'review_date'.",
                    field="approval_status",
                )
            )
        elif reviewer.lower() == author.lower():
            issues.append(
                _issue(
                    "VAL-GOV-001",
                    "error",
                    "Separation of duties violated: 'reviewing_clinician' cannot equal 'clinical_author'.",
                    field="reviewing_clinician",
                )
            )

    # 3. Scenario review_status self-contradiction check
    if scenario is not None:
        scn_status = str(scenario.get("review_status") or "")
        low_scn = scn_status.lower()
        if ("draft" in low_scn or "not reviewed" in low_scn) and "validated physiological" in low_scn:
            issues.append(
                _issue(
                    "VAL-GOV-002",
                    "error",
                    f"Scenario '{cid}' review_status contradicts itself by claiming 'Validated' while marked DRAFT: {scn_status!r}",
                    field="scenario.review_status",
                )
            )

    # 4. Run deterministic Medical Linter v2
    linter_report = lint_case_package(case, scenario=scenario)
    for f in linter_report.get("findings", []):
        if f.get("severity") == "error":
            issues.append(_issue(f["rule_id"], "error", f["message"], field=f.get("field", "")))

    # 5. Dialogue consistency & clinical intervention/medication safety checks
    issues.extend(check_dialogue_consistency(case, scenario=scenario, reply_fn=reply_fn))
    issues.extend(check_intervention_and_medication_safety(case, scenario=scenario))

    technical_errors = [i for i in issues if i["severity"] == "error"]
    technical_passed = len(technical_errors) == 0

    pilot_approved = bool(
        technical_passed
        and approval_status == "faculty_approved"
        and bool(reviewer)
        and bool(review_date)
        and reviewer.lower() != author.lower()
    )

    if require_faculty_approval and not pilot_approved:
        issues.append(
            _issue(
                "VAL-PILOT-001",
                "error",
                f"Case '{cid}' lacks documented qualified clinical faculty approval (current approval_status={approval_status!r}); blocked from pilot certification.",
                field="approval_status",
            )
        )

    final_errors = [i for i in issues if i["severity"] == "error"]
    return {
        "validator_version": VALIDATOR_VERSION,
        "case_id": cid,
        "version": case.get("version"),
        "clinical_review_priority": case.get("clinical_review_priority") or CLINICAL_REVIEW_PRIORITY_INVENTORY.get(cid, "standard"),
        "approval_status": approval_status,
        "reviewing_clinician": case.get("reviewing_clinician"),
        "review_date": case.get("review_date"),
        "technical_consistency_passed": technical_passed,
        "pilot_approved": pilot_approved,
        "passed": len(final_errors) == 0,
        "errors": final_errors,
        "warnings": [f for f in linter_report.get("findings", []) if f.get("severity") == "warning"],
        "disclaimer": VALIDATION_DISCLAIMER,
    }


def validate_all_builtin_cases(
    *,
    require_faculty_approval: bool = False,
    reply_fn: Callable[[dict[str, Any], str], str] | None = None,
) -> dict[str, Any]:
    """Validate all 12 built-in cases and paired scenarios and return an inventory governance report."""
    import case_lifecycle

    cases = case_lifecycle.load_builtin_cases()
    scenarios_dir = Path(__file__).resolve().parent / "scenarios"
    results: dict[str, dict[str, Any]] = {}
    for cid, case in cases.items():
        scn_path = scenarios_dir / f"{cid}.json"
        scn = json.loads(scn_path.read_text(encoding="utf-8")) if scn_path.exists() else None
        results[cid] = validate_clinical_case(
            case,
            scenario=scn,
            require_faculty_approval=require_faculty_approval,
            reply_fn=reply_fn,
        )

    tech_ok = sum(1 for r in results.values() if r["technical_consistency_passed"])
    pilot_ok = sum(1 for r in results.values() if r["pilot_approved"])
    return {
        "validator_version": VALIDATOR_VERSION,
        "total_cases": len(results),
        "technically_consistent_count": tech_ok,
        "faculty_approved_count": pilot_ok,
        "pending_faculty_review_count": len(results) - pilot_ok,
        "all_technically_consistent": tech_ok == len(results),
        "all_pilot_approved": pilot_ok == len(results),
        "disclaimer": VALIDATION_DISCLAIMER,
        "cases": results,
    }
