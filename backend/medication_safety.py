"""Centralized Medication Catalogue & Intervention Safety Service (WP-08).

Enforces deterministic, server-side medication and clinical intervention safety:
  1. Strict formulary catalogue validation: unknown medication IDs are rejected.
  2. Route validation against each medication's permitted administration routes.
  3. Numeric dose & unit validation against safe educational dosing bounds.
  4. Dosing frequency validation against standard clinical schedules.
  5. Patient-specific contraindications: allergies, beta-lactam/sulfa/NSAID
     cross-reactivity, pregnancy teratogenicity, renal nephrotoxicity,
     haemodynamic hypotension (nitrates/GTN), paediatric aspirin (Reye risk),
     paediatric fixed adult fluid boluses, and active haemorrhage antiplatelets.
  6. Duplicate administration prevention unless explicitly permitted by the
     medication specification or scenario configuration.
  7. Clinical intervention prerequisite validation (e.g., DKA IV fluids prior to
     fixed-rate IV insulin infusion) across BOTH bedside `/intervene` AND
     pharmacy `/prescriptions` / `/administer`.

IMPORTANT CLINICAL GOVERNANCE NOTICE:
All medication rules are educational simulation rules pending formal review and
approval by a qualified clinician / clinical pharmacist before student pilot use.
"""
from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from typing import Any

import clinical_rules


class MedicationValidationError(ValueError):
    """Raised when a medication order fails catalogue, route, dose, frequency, or duplicate validation."""

    def __init__(self, message: str, *, code: str = "invalid_medication_order"):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class MedicationSpec:
    med_id: str
    allowed_routes: frozenset[str]
    dose_bounds: dict[str, tuple[float, float]]  # normalized unit -> (min_val, max_val)
    allow_repeat_administration: bool = False


ALLOWED_FREQUENCIES: frozenset[str] = frozenset(
    {
        "stat",
        "once",
        "single dose",
        "od",
        "once daily",
        "daily",
        "bd",
        "bid",
        "twice daily",
        "tds",
        "tid",
        "three times daily",
        "qds",
        "qid",
        "four times daily",
        "prn",
        "as needed",
        "continuous",
        "infusion",
        "titrated",
        "q4h",
        "q6h",
        "q8h",
        "q12h",
        "q24h",
        "every 4 hours",
        "every 6 hours",
        "every 8 hours",
        "every 12 hours",
        "every 24 hours",
        "0, 8, 24, 36, 48, 60h",
    }
)

MEDICATION_SPECS: dict[str, MedicationSpec] = {
    "oxygen-15l": MedicationSpec(
        med_id="oxygen-15l",
        allowed_routes=frozenset({"inhaled", "inhalation", "inhaled (nrb mask)", "nrb mask", "non-rebreather mask", "mask", "nasal cannula", "venturi mask"}),
        dose_bounds={"l/min": (1.0, 15.0), "%": (24.0, 100.0)},
        allow_repeat_administration=False,
    ),
    "iv-nacl-500": MedicationSpec(
        med_id="iv-nacl-500",
        allowed_routes=frozenset({"iv", "iv bolus", "iv infusion", "io"}),
        dose_bounds={"ml": (50.0, 1000.0), "l": (0.05, 1.0), "ml/kg": (5.0, 30.0)},
        allow_repeat_administration=True,
    ),
    "iv-hartmanns-1000": MedicationSpec(
        med_id="iv-hartmanns-1000",
        allowed_routes=frozenset({"iv", "iv bolus", "iv infusion", "io"}),
        dose_bounds={"ml": (100.0, 2000.0), "l": (0.1, 2.0), "ml/kg": (5.0, 30.0)},
        allow_repeat_administration=True,
    ),
    "artemether-lumefantrine": MedicationSpec(
        med_id="artemether-lumefantrine",
        allowed_routes=frozenset({"po", "oral"}),
        dose_bounds={"tablets": (1.0, 4.0), "tablet": (1.0, 4.0), "tab": (1.0, 4.0), "tabs": (1.0, 4.0), "mg": (20.0, 480.0)},
        allow_repeat_administration=False,
    ),
    "iv-ceftriaxone": MedicationSpec(
        med_id="iv-ceftriaxone",
        allowed_routes=frozenset({"iv", "iv bolus", "iv infusion", "im"}),
        dose_bounds={"g": (0.25, 4.0), "mg": (250.0, 4000.0), "mg/kg": (20.0, 100.0)},
        allow_repeat_administration=False,
    ),
    "iv-co-amoxiclav": MedicationSpec(
        med_id="iv-co-amoxiclav",
        allowed_routes=frozenset({"iv", "iv bolus", "iv infusion"}),
        dose_bounds={"g": (0.6, 1.2), "mg": (250.0, 1200.0), "mg/kg": (20.0, 40.0)},
        allow_repeat_administration=False,
    ),
    "penicillin-g": MedicationSpec(
        med_id="penicillin-g",
        allowed_routes=frozenset({"iv", "iv bolus", "iv infusion", "im"}),
        dose_bounds={"mu": (0.6, 4.8), "g": (0.6, 2.4), "mg": (600.0, 2400.0)},
        allow_repeat_administration=False,
    ),
    "po-amoxicillin-peds": MedicationSpec(
        med_id="po-amoxicillin-peds",
        allowed_routes=frozenset({"po", "oral"}),
        dose_bounds={"mg": (125.0, 1000.0), "mg/kg": (20.0, 90.0), "mg/kg/dose": (20.0, 50.0)},
        allow_repeat_administration=False,
    ),
    "iv-gentamicin": MedicationSpec(
        med_id="iv-gentamicin",
        allowed_routes=frozenset({"iv", "iv infusion", "im"}),
        dose_bounds={"mg/kg": (1.0, 7.0), "mg": (40.0, 500.0)},
        allow_repeat_administration=False,
    ),
    "iv-labetalol": MedicationSpec(
        med_id="iv-labetalol",
        allowed_routes=frozenset({"iv", "iv / po", "iv bolus", "iv infusion", "po", "oral"}),
        dose_bounds={"mg": (10.0, 400.0)},
        allow_repeat_administration=True,
    ),
    "iv-mgso4": MedicationSpec(
        med_id="iv-mgso4",
        allowed_routes=frozenset({"iv", "iv infusion", "im"}),
        dose_bounds={"g": (1.0, 6.0), "g/hr": (0.5, 2.0)},
        allow_repeat_administration=False,
    ),
    "po-enalapril": MedicationSpec(
        med_id="po-enalapril",
        allowed_routes=frozenset({"po", "oral"}),
        dose_bounds={"mg": (2.5, 40.0)},
        allow_repeat_administration=False,
    ),
    "iv-morphine": MedicationSpec(
        med_id="iv-morphine",
        allowed_routes=frozenset({"iv", "sc", "im"}),
        dose_bounds={"mg": (1.0, 15.0), "mg/kg": (0.05, 0.2)},
        allow_repeat_administration=True,
    ),
    "po-paracetamol": MedicationSpec(
        med_id="po-paracetamol",
        allowed_routes=frozenset({"po", "po / iv", "oral", "iv", "pr"}),
        dose_bounds={"g": (0.1, 1.0), "mg": (100.0, 1000.0), "mg/kg": (10.0, 20.0)},
        allow_repeat_administration=False,
    ),
    "po-aspirin-300": MedicationSpec(
        med_id="po-aspirin-300",
        allowed_routes=frozenset({"po", "po (chewed)", "oral", "chewed"}),
        dose_bounds={"mg": (75.0, 325.0)},
        allow_repeat_administration=False,
    ),
    "sl-gtn-400": MedicationSpec(
        med_id="sl-gtn-400",
        allowed_routes=frozenset({"sublingual", "sl"}),
        dose_bounds={"mcg": (200.0, 800.0), "ug": (200.0, 800.0), "mg": (0.2, 0.8)},
        allow_repeat_administration=True,
    ),
    "iv-insulin-actrapid": MedicationSpec(
        med_id="iv-insulin-actrapid",
        allowed_routes=frozenset({"iv", "iv infusion"}),
        dose_bounds={"units/kg/hr": (0.05, 0.2), "u/kg/hr": (0.05, 0.2), "units/hr": (1.0, 15.0), "u/hr": (1.0, 15.0)},
        allow_repeat_administration=False,
    ),
    "iv-oxytocin-pph": MedicationSpec(
        med_id="iv-oxytocin-pph",
        allowed_routes=frozenset({"iv", "iv / im", "iv infusion", "im"}),
        dose_bounds={"iu": (5.0, 40.0), "units": (5.0, 40.0)},
        allow_repeat_administration=False,
    ),
    "iv-tranexamic-acid": MedicationSpec(
        med_id="iv-tranexamic-acid",
        allowed_routes=frozenset({"iv", "iv infusion", "iv bolus"}),
        dose_bounds={"g": (0.5, 2.0), "mg": (500.0, 2000.0)},
        allow_repeat_administration=False,
    ),
    "iv-dextrose-10-peds": MedicationSpec(
        med_id="iv-dextrose-10-peds",
        allowed_routes=frozenset({"iv", "iv bolus", "io"}),
        dose_bounds={"ml/kg": (1.0, 5.0), "ml": (10.0, 250.0)},
        allow_repeat_administration=True,
    ),
}

# Explicit approved formulary shorthand aliases -> canonical formulary med_id.
# Unlisted medication IDs remain strictly rejected by get_catalogue_medication().
MEDICATION_ALIASES: dict[str, str] = {
    "ceftriaxone": "iv-ceftriaxone",
    "benzylpenicillin": "penicillin-g",
}

_DOSE_REGEX = re.compile(
    r"(?P<sign>-?)\s*(?P<num>\d+(?:\.\d+)?)(?:\s*-\s*(?P<high>\d+(?:\.\d+)?))?\s*"
    r"(?P<unit>units/kg/hr|u/kg/hr|units/hr|u/hr|mg/kg/dose|mg/kg|ml/kg|l/min|g/hr|tablets|tablet|tabs|tab|units|mcg|ug|mu|mg|ml|iu|g|l|%)\b",
    re.IGNORECASE,
)


def _norm_route(route: str) -> str:
    return re.sub(r"\s+", " ", (route or "").strip().lower())


def _norm_freq(freq: str) -> str:
    return re.sub(r"\s+", " ", (freq or "").strip().lower())


def get_catalogue_medication(
    med_id: str,
    catalogue: list[dict[str, Any]],
) -> tuple[dict[str, Any], MedicationSpec]:
    """Lookup medication in the authoritative hospital formulary; reject unknown IDs."""
    cleaned = (med_id or "").strip().lower()
    if not cleaned:
        raise MedicationValidationError("Medication ID ('med_id') is required.", code="unknown_medication_id")
    cleaned = MEDICATION_ALIASES.get(cleaned, cleaned)
    med_def = next((m for m in catalogue if str(m.get("med_id", "")).lower() == cleaned), None)
    spec = MEDICATION_SPECS.get(cleaned)
    if not med_def or not spec:
        raise MedicationValidationError(
            f"Unknown medication ID '{med_id}'. Orders must select an approved medication from the hospital formulary catalogue.",
            code="unknown_medication_id",
        )
    return med_def, spec


def validate_route(route: str | None, med_def: dict[str, Any], spec: MedicationSpec) -> str:
    """Validate administration route against permitted routes for the medication."""
    raw = (route if route is not None and route.strip() else med_def["route"]).strip()
    norm = _norm_route(raw)
    if norm not in spec.allowed_routes:
        allowed_display = ", ".join(sorted(spec.allowed_routes))
        raise MedicationValidationError(
            f"Invalid route '{raw}' for '{med_def['name']}' ({spec.med_id}). Permitted route(s): {allowed_display}.",
            code="invalid_medication_route",
        )
    return raw


def validate_dose(dose: str | None, med_def: dict[str, Any], spec: MedicationSpec) -> str:
    """Validate numeric dose and unit against safe dosing bounds for the medication."""
    raw = (dose if dose is not None and dose.strip() else med_def["default_dose"]).strip()
    if re.search(r"(?:^|\s)-\s*\d", raw):
        raise MedicationValidationError(
            f"Invalid negative dose '{raw}' for '{med_def['name']}' ({spec.med_id}).",
            code="invalid_medication_dose",
        )

    matches = list(_DOSE_REGEX.finditer(raw))
    if not matches:
        raise MedicationValidationError(
            f"Invalid or unparseable dose '{raw}' for '{med_def['name']}' ({spec.med_id}). "
            f"Specify a numeric dose with valid unit ({', '.join(sorted(spec.dose_bounds.keys()))}).",
            code="invalid_medication_dose",
        )

    matched_valid_unit = False
    for m in matches:
        unit = m.group("unit").lower()
        if unit not in spec.dose_bounds:
            continue
        matched_valid_unit = True
        low_v = float(m.group("num"))
        high_v = float(m.group("high")) if m.group("high") else low_v
        min_b, max_b = spec.dose_bounds[unit]
        if low_v <= 0 or high_v <= 0:
            raise MedicationValidationError(
                f"Dose '{raw}' must be strictly positive for '{med_def['name']}'.",
                code="invalid_medication_dose",
            )
        if low_v < min_b or high_v > max_b:
            raise MedicationValidationError(
                f"Unsafe or out-of-range dose '{raw}' for '{med_def['name']}' ({spec.med_id}): "
                f"permitted {unit} range is {min_b:g}–{max_b:g} {unit}.",
                code="invalid_medication_dose",
            )

    if not matched_valid_unit:
        raise MedicationValidationError(
            f"Unsupported dose unit in '{raw}' for '{med_def['name']}' ({spec.med_id}). "
            f"Permitted unit(s): {', '.join(sorted(spec.dose_bounds.keys()))}.",
            code="invalid_medication_dose",
        )
    return raw


def validate_frequency(frequency: str | None) -> str:
    """Validate dosing frequency against standard clinical schedule expressions."""
    raw = (frequency or "STAT").strip()
    norm = _norm_freq(raw)
    if norm in ALLOWED_FREQUENCIES:
        return raw
    if re.fullmatch(r"(?:every|q)\s*\d{1,2}\s*(?:h|hr|hrs|hours?)", norm):
        return raw
    raise MedicationValidationError(
        f"Invalid dosing frequency '{raw}'. Use a standard schedule (e.g. STAT, OD, BD, TDS, Q8H, PRN, continuous).",
        code="invalid_medication_frequency",
    )


def check_duplicate_administration(
    db: sqlite3.Connection,
    *,
    session_id: int,
    med_id: str,
    spec: MedicationSpec,
    scenario: dict[str, Any] | None = None,
    exclude_prescription_id: str | None = None,
) -> None:
    """Block duplicate administration of the same medication unless explicitly permitted by spec or scenario."""
    scn_repeatable = set((scenario or {}).get("allow_repeat_medications") or [])
    if spec.allow_repeat_administration or med_id in scn_repeatable:
        return

    if exclude_prescription_id:
        prior = db.execute(
            """SELECT prescription_id, administered_at FROM prescriptions
               WHERE session_id=? AND med_id=? AND status='administered' AND prescription_id!=?
               LIMIT 1""",
            (session_id, med_id, exclude_prescription_id),
        ).fetchone()
    else:
        prior = db.execute(
            """SELECT prescription_id, administered_at FROM prescriptions
               WHERE session_id=? AND med_id=? AND status='administered'
               LIMIT 1""",
            (session_id, med_id),
        ).fetchone()
    if prior:
        raise MedicationValidationError(
            f"DUPLICATE MEDICATION ADMINISTRATION BLOCKED: '{med_id}' was already administered in this encounter "
            f"(prescription {prior['prescription_id']} at {prior['administered_at']}). Repeat dosing is not permitted for this scenario.",
            code="duplicate_medication_administration",
        )


def evaluate_patient_medication_safety(
    *,
    case: dict[str, Any],
    scenario: dict[str, Any] | None,
    med_def: dict[str, Any],
    final_dose: str,
    final_route: str,
    current_vitals: dict[str, Any] | None = None,
    done_interventions: set[str] | list[str] | None = None,
) -> list[str]:
    """Run all patient-specific contraindication, parameter, and intervention-prerequisite checks."""
    med_id = str(med_def["med_id"]).lower()
    med_name = str(med_def["name"])
    check_str = f"{med_id} {med_name} {final_dose}"
    flags = list(clinical_rules.check_medication_contraindications(case, [check_str], scn=scenario))

    # 1. Haemodynamic parameter check: nitrates / GTN contraindicated in hypotension (SBP < 90)
    vitals = current_vitals or {}
    sbp = vitals.get("sbp")
    if med_id == "sl-gtn-400" and sbp is not None and float(sbp) < 90.0:
        flags.append(
            f"Haemodynamic contraindication: Glyceryl Trinitrate (GTN) is contraindicated in hypotension (current SBP {int(sbp)} mmHg < 90 mmHg)."
        )

    # 2. Paediatric demographic safety checks
    age = case.get("age")
    sex_low = str(case.get("sex") or "").lower()
    is_child_under_16 = (isinstance(age, (int, float)) and age < 16) or "child" in sex_low or "infant" in sex_low
    is_child_under_12 = (isinstance(age, (int, float)) and age < 12) or "child" in sex_low or "infant" in sex_low

    if med_id == "po-aspirin-300" and is_child_under_16:
        flags.append(
            "Paediatric safety contraindication: Aspirin is contraindicated in children under 16 years due to Reye syndrome risk."
        )
    if med_id == "iv-hartmanns-1000" and is_child_under_12:
        # Block fixed adult 1000 mL bolus unless explicitly ordered in mL/kg
        if "ml/kg" not in final_dose.lower():
            flags.append(
                "Paediatric fluid safety alert: Adult 1000 mL fixed bolus is contraindicated in young children; prescribe weight-based mL/kg dosing."
            )

    # 3. Active obstetric / major haemorrhage antiplatelet contraindication
    diag_and_facts = (str(case.get("diagnosis") or "") + " " + str(case.get("opening") or "")).lower()
    if med_id == "po-aspirin-300" and any(k in diag_and_facts for k in ("haemorrhage", "hemorrhage", "bleeding heavily", "postpartum")):
        flags.append(
            "Haemorrhage contraindication: Aspirin/antiplatelets are contraindicated during active major or obstetric haemorrhage."
        )

    # 4. Linked clinical intervention prerequisites (e.g., DKA IV fluids required prior to IV insulin)
    sim_key = med_def.get("sim_intervention")
    if sim_key and scenario and isinstance(scenario.get("interventions"), dict) and sim_key in scenario["interventions"]:
        done_list = list(done_interventions) if done_interventions is not None else []
        iv_verdict = clinical_rules.validate_intervention(scenario, case, sim_key, done_interventions=done_list)
        if not iv_verdict.allowed:
            # Skip unspecified-agent allergy block when a specific safe agent was ordered via pharmacy
            if iv_verdict.code != clinical_rules.CODE_AGENT_UNSPECIFIED_ALLERGY:
                flags.append(iv_verdict.message)

    return flags
