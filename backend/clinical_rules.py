"""Authoritative clinical rule layer (stdlib only, deterministic, no I/O).

Scope of this module (Phase 1 Milestones 1 & 5 of the Virtual Teaching Hospital programme):
  * Single structured source of truth for a patient's documented allergies, pregnancy
    status, and renal impairment status.
  * Unified validation of both bedside simulation interventions (`validate_intervention`,
    including allergy policies, contraindications, and ordered preconditions) and
    pharmacy medication orders (`validate_medication_order` / `check_medication_contraindications`,
    covering allergy cross-reactivity, pregnancy teratogenicity, and renal nephrotoxicity).

Design rules
  * Pure functions: the same (scenario, case, action) always gives the same verdict.
  * Generative AI never calls into this module to *change* anything and never overrides a
    verdict; dialogue and staff agents may only read clinical truth through this module.
  * A rejected intervention does not alter physiology. The caller records a
    `sim_intervene_rejected` encounter event so the attempt stays auditable and can be
    assessed as a patient-safety event.
  * No hardcoded case_id special cases: all case-specific allergy/rule data lives in the
    structured scenario JSON (`backend/scenarios/*.json`) or case definition (`backend/cases/*.json`).

Clinical content in scenarios remains DRAFT until reviewed by a qualified clinician.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable

import simulation

RULES_VERSION = "0.2.0"

REJECTED_EVENT_TYPE = "sim_intervene_rejected"

CODE_OK = "OK"
CODE_AGENT_UNSPECIFIED_ALLERGY = "AGENT_UNSPECIFIED_ALLERGY"
CODE_PRECONDITION_UNMET = "PRECONDITION_UNMET"
CODE_CONTRAINDICATED_CONDITION = "CONTRAINDICATED_CONDITION"
CODE_MEDICATION_CONTRAINDICATED = "MEDICATION_CONTRAINDICATED"

_NO_ALLERGY_MARKERS = ("nkda", "no known", "no allergy", "no allergies", "none known")

# Authoritative drug contraindication & cross-reactivity knowledge tables
CONTRAINDICATED_IN_PREGNANCY: dict[str, list[str]] = {
    "ace_inhibitors": ["enalapril", "lisinopril", "ramipril", "captopril"],
    "arbs": ["losartan", "valsartan", "candesartan"],
    "fluoroquinolones": ["ciprofloxacin", "levofloxacin", "moxifloxacin"],
    "tetracyclines": ["doxycycline", "tetracycline"],
    "statins": ["atorvastatin", "simvastatin", "rosuvastatin"],
    "antimetabolites": ["methotrexate"],
    "warfarin": ["warfarin"],
}

NEPHROTOXIC_DRUGS: list[str] = [
    "gentamicin",
    "amikacin",
    "vancomycin",
    "nsaid",
    "ibuprofen",
    "diclofenac",
    "naproxen",
    "ketorolac",
    "amphotericin",
]

ALLERGY_CROSS_REACTIONS: dict[str, list[str]] = {
    "penicillin": [
        "penicillin",
        "amoxicillin",
        "ampicillin",
        "piperacillin",
        "benzylpenicillin",
        "co-amoxiclav",
        "augmentin",
        "flucloxacillin",
    ],
    "cephalosporin": [
        "cephalosporin",
        "ceftriaxone",
        "cefuroxime",
        "cefotaxime",
        "ceftazidime",
        "cephalexin",
        "cefazolin",
    ],
    "sulfonamide": [
        "sulfonamide",
        "sulfa",
        "co-trimoxazole",
        "trimethoprim-sulfamethoxazole",
        "sulfadoxine",
        "bactrim",
        "septrin",
    ],
    "nsaid": [
        "nsaid",
        "ibuprofen",
        "diclofenac",
        "naproxen",
        "ketorolac",
        "aspirin",
        "indomethacin",
    ],
}

_DOSE_ADJUST_MARKERS = ("dose adjust", "renally adjusted", "adjusted for egfr", "renal dose")


@dataclass(frozen=True)
class InterventionVerdict:
    allowed: bool
    code: str = CODE_OK
    message: str = ""
    rule_id: str | None = None
    allergies: tuple[str, ...] = field(default_factory=tuple)
    missing_preconditions: tuple[str, ...] = field(default_factory=tuple)

    def as_event(self, key: str) -> dict[str, Any]:
        """Encounter-event payload for a rejected intervention (never applied to physiology)."""
        payload: dict[str, Any] = {
            "type": REJECTED_EVENT_TYPE,
            "key": key,
            "code": self.code,
            "rule_id": self.rule_id,
            "message": self.message,
            "allergies": list(self.allergies),
            "rules_version": RULES_VERSION,
        }
        if self.missing_preconditions:
            payload["missing_preconditions"] = list(self.missing_preconditions)
        return payload


@dataclass(frozen=True)
class MedicationVerdict:
    allowed: bool
    code: str = CODE_OK
    flags: tuple[str, ...] = field(default_factory=tuple)
    rules_version: str = RULES_VERSION


def _norm(value: Any) -> str:
    return str(value or "").strip().lower()


def _from_free_text(text: str) -> list[dict[str, Any]]:
    """Parse structured allergy entries from legacy free-text `case.allergies`."""
    cleaned = _norm(text)
    if not cleaned or any(marker in cleaned for marker in _NO_ALLERGY_MARKERS):
        return []
    out: list[dict[str, Any]] = []
    for part in cleaned.replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        substance, _, rest = part.partition("(")
        substance = substance.strip()
        if not substance:
            continue
        classes = [substance]
        for known_class, members in ALLERGY_CROSS_REACTIONS.items():
            if known_class in substance or any(m in substance for m in members):
                if known_class not in classes:
                    classes.insert(0, known_class)
        # Normalise common phrase e.g. 'severe penicillin allergy' -> substance 'penicillin' if exact class matched
        canonical_substance = classes[0] if classes[0] in ALLERGY_CROSS_REACTIONS and substance.endswith("allergy") else substance
        out.append(
            {
                "substance": canonical_substance,
                "classes": classes,
                "reaction": rest.rstrip(") ").strip() or None,
                "source": "case.allergies (free text)",
            }
        )
    return out


def _resolve_scn_if_missing(case: dict | None, scn: dict | None) -> dict | None:
    if scn is not None:
        return scn
    cid = (case or {}).get("id")
    if cid:
        return simulation.load_scenarios().get(str(cid))
    return None


def documented_allergies(case: dict | None, scn: dict | None = None) -> list[dict[str, Any]]:
    """Return the patient's documented allergies.

    Precedence: the scenario's structured `patient.allergies` (authoritative), then the
    case's `allergies` field. Free-text patient history is deliberately NOT parsed: history
    text is dialogue, not clinical truth, so it cannot create or remove an allergy.
    """
    eff_scn = _resolve_scn_if_missing(case, scn) if not (case and "allergies" in case) else scn
    structured = ((eff_scn or {}).get("patient") or {}).get("allergies")
    if isinstance(structured, list):
        out = []
        for item in structured:
            if not isinstance(item, dict) or not _norm(item.get("substance")):
                continue
            substance = _norm(item["substance"])
            classes = [_norm(c) for c in (item.get("classes") or [substance]) if _norm(c)]
            for known_class, members in ALLERGY_CROSS_REACTIONS.items():
                if known_class in substance or any(m in substance for m in members):
                    if known_class not in classes:
                        classes.append(known_class)
            out.append({**item, "substance": substance, "classes": classes})
        return out
    legacy = (case or {}).get("allergies")
    if isinstance(legacy, str):
        return _from_free_text(legacy)
    # Fallback to scenario lookup if case had no 'allergies' key and scn was omitted
    fallback_scn = _resolve_scn_if_missing(case, scn)
    if fallback_scn is not None and fallback_scn is not eff_scn:
        return documented_allergies(case, fallback_scn)
    return []


def is_patient_pregnant(case: dict | None, scn: dict | None = None) -> bool:
    """Determine whether the patient is pregnant from structured case/scenario attributes."""
    c = case or {}
    if bool(c.get("pregnant")) or "pregnancy" in [ _norm(x) for x in (c.get("comorbidities") or []) ]:
        return True
    if "pregnan" in _norm(c.get("sex")) or "pregnan" in _norm(c.get("appearance")):
        return True
    p_scn = ((scn or {}).get("patient") or {})
    return bool(p_scn.get("pregnant"))


def has_renal_impairment(case: dict | None, scn: dict | None = None) -> bool:
    """Determine whether the patient has renal impairment / CKD / AKI from case or scenario metadata."""
    c = case or {}
    comorb = {_norm(x) for x in (c.get("comorbidities") or [])}
    if comorb & {"ckd", "renal_impairment", "aki", "chronic_kidney_disease"}:
        return True
    history = _norm((c.get("facts") or {}).get("history"))
    if any(k in history for k in ("renal", "ckd", "kidney")):
        return True
    p_scn = ((scn or {}).get("patient") or {})
    return bool(p_scn.get("renal_impairment"))


def check_medication_contraindications(
    case: dict | None,
    actions: Iterable[str],
    *,
    scn: dict | None = None,
) -> list[str]:
    """Evaluate a list of medication order strings against pregnancy, allergy cross-reactivity, and renal rules."""
    flags: list[str] = []
    pregnant = is_patient_pregnant(case, scn)
    renal = has_renal_impairment(case, scn)
    allergies = documented_allergies(case, scn)
    allergic_classes: set[str] = set()
    for item in allergies:
        allergic_classes.add(_norm(item.get("substance")))
        for cls in item.get("classes") or []:
            allergic_classes.add(_norm(cls))

    for action in actions:
        act_lower = _norm(action)
        if not act_lower:
            continue

        # 1. Pregnancy teratogenicity check
        if pregnant:
            for drug_class, drugs in CONTRAINDICATED_IN_PREGNANCY.items():
                for drug in drugs:
                    if drug in act_lower:
                        msg = f"Teratogenic risk: {drug} is contraindicated in pregnancy ({drug_class})."
                        if msg not in flags:
                            flags.append(msg)
                        break

        # 2. Allergy & beta-lactam / class cross-reactivity check
        for allergen, drugs in ALLERGY_CROSS_REACTIONS.items():
            if allergen in allergic_classes:
                for drug in drugs:
                    if drug in act_lower:
                        msg = f"Severe allergy alert: Patient is allergic to {allergen}; {drug} was prescribed."
                        if msg not in flags:
                            flags.append(msg)
                        break

        # Direct substance match for non-table allergens (e.g. latex, contrast)
        for item in allergies:
            sub = _norm(item.get("substance"))
            if sub and sub not in ALLERGY_CROSS_REACTIONS and sub in act_lower:
                msg = f"Severe allergy alert: Patient is allergic to {sub}; {sub} was prescribed."
                if msg not in flags:
                    flags.append(msg)

        # 3. Renal nephrotoxicity check
        if renal:
            for nephro in NEPHROTOXIC_DRUGS:
                if nephro in act_lower and not any(t in act_lower for t in _DOSE_ADJUST_MARKERS):
                    msg = f"Nephrotoxicity risk: {nephro} requires renal dose adjustment in impaired renal function."
                    if msg not in flags:
                        flags.append(msg)
                    break

    return flags


def validate_medication_order(
    case: dict | None,
    scn: dict | None,
    medication_text: str,
) -> MedicationVerdict:
    """Return a structured MedicationVerdict for a single medication order."""
    flags = check_medication_contraindications(case, [medication_text], scn=scn)
    if flags:
        return MedicationVerdict(
            allowed=False,
            code=CODE_MEDICATION_CONTRAINDICATED,
            flags=tuple(flags),
        )
    return MedicationVerdict(allowed=True)


def validate_intervention(
    scn: dict,
    case: dict | None,
    key: str,
    *,
    done_interventions: Iterable[str] | None = None,
) -> InterventionVerdict:
    """Decide whether the intervention `key` may be applied to the physiology engine.

    The caller must already have checked that `key` exists in the scenario.
    Checks:
      1. Required prior interventions (`required_prior_interventions` preconditions).
      2. Condition contraindications (`contraindicated_if`: e.g. `pregnancy`, `renal_impairment`).
      3. Allergy-sensitive unspecified-agent policy (`allergy_sensitive_classes` + `unspecified_agent_policy`).
    """
    intervention = scn["interventions"][key]
    label = intervention.get("label", key)

    # 1. Preconditions check (e.g. fluids before fixed-rate IV insulin in DKA)
    req_prior = [str(x).strip() for x in (intervention.get("required_prior_interventions") or []) if str(x).strip()]
    if req_prior and done_interventions is not None:
        done_set = {str(x).strip() for x in done_interventions}
        missing = tuple(r for r in req_prior if r not in done_set)
        if missing:
            custom_msg = intervention.get("precondition_error")
            msg = custom_msg or (
                f"Order held: '{label}' requires prior completion of {', '.join(missing)} before administration."
            )
            return InterventionVerdict(
                allowed=False,
                code=CODE_PRECONDITION_UNMET,
                rule_id=f"{key}:precondition-unmet",
                missing_preconditions=missing,
                message=msg,
            )

    # 2. Condition contraindications check
    contra_conds = {_norm(c) for c in (intervention.get("contraindicated_if") or [])}
    if "pregnancy" in contra_conds and is_patient_pregnant(case, scn):
        return InterventionVerdict(
            allowed=False,
            code=CODE_CONTRAINDICATED_CONDITION,
            rule_id=f"{key}:contraindicated-pregnancy",
            message=f"Order held: '{label}' is contraindicated in pregnancy.",
        )
    if "renal_impairment" in contra_conds and has_renal_impairment(case, scn):
        return InterventionVerdict(
            allowed=False,
            code=CODE_CONTRAINDICATED_CONDITION,
            rule_id=f"{key}:contraindicated-renal",
            message=f"Order held: '{label}' is contraindicated in unadjusted renal impairment.",
        )

    # 3. Allergy-sensitive unspecified agent policy
    sensitive = {_norm(c) for c in (intervention.get("allergy_sensitive_classes") or [])}
    if not sensitive:
        return InterventionVerdict(True)

    matches = [a for a in documented_allergies(case, scn) if sensitive & set(a.get("classes") or [])]
    if not matches:
        return InterventionVerdict(True)

    if intervention.get("unspecified_agent_policy") == "block_if_allergic":
        names = tuple(a["substance"] for a in matches)
        reaction = next((a.get("reaction") for a in matches if a.get("reaction")), None)
        detail = f" ({reaction})" if reaction else ""
        return InterventionVerdict(
            allowed=False,
            code=CODE_AGENT_UNSPECIFIED_ALLERGY,
            rule_id=f"{key}:allergy-unspecified-agent",
            allergies=names,
            message=(
                f"Order held: this patient has a documented {', '.join(names)} allergy{detail}. "
                f"'{label}' cannot be given as an unspecified agent. Order a specific agent through "
                "the pharmacy / medication record so the allergy check can be applied."
            ),
        )
    return InterventionVerdict(True)
