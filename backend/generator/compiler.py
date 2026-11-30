"""Procedural Clinical Compiler (Case Factory 2.0 backward-compatible facade).

Delegates compilation to Case Factory 2.0 (`factory.generate_case_package`) so
every compiled case is deterministically seeded, medically linted across all 17
dimensions, and paired with its authoritative SimulationScenario, AssessmentBlueprint,
and EvidenceBundle while preserving backward compatibility with legacy callers/tests.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from . import factory, variation

ARCHETYPES_DIR = factory.ARCHETYPES_DIR
PHENOTYPE_PROFILES = variation.DEMOGRAPHIC_PROFILES


def load_archetypes(directory: Path = ARCHETYPES_DIR) -> dict[str, dict[str, Any]]:
    return factory.load_archetypes(directory)


def compile_scenario(
    archetype_id: str,
    phenotype: str = "black-male",
    age: int | None = None,
    comorbidities: list[str] | None = None,
    setting: str = "emergency_department",
    custom_seed: str | None = None,
    **kwargs: Any,
) -> dict[str, Any]:
    """Procedurally compile an archetype into a linted case dictionary with attached simulation_scenario."""
    # Map legacy setting aliases cleanly into Case Factory 2.0 resource_settings
    setting_map = {
        "resuscitation_bay": "emergency_department",
        "pediatric_emergency": "emergency_department",
        "emergency_department": "emergency_department",
        "tertiary_icu": "tertiary_icu",
        "district_hospital": "district_hospital",
        "primary_health_centre": "primary_health_centre",
        "rural_clinic": "rural_clinic",
    }
    resource_setting = setting_map.get(setting, "emergency_department")
    instance = factory.generate_case_package(
        archetype_id=archetype_id,
        phenotype=phenotype,
        age=float(age) if age is not None else None,
        comorbidities=comorbidities or [],
        resource_setting=resource_setting,
        seed=custom_seed,
        raise_on_lint_error=True,
        **kwargs,
    )
    case_out = dict(instance.case)
    case_out["setting"] = setting
    case_out["simulation_scenario"] = instance.simulation_scenario.model_dump()
    case_out["assessment_blueprint"] = instance.assessment_blueprint.model_dump()
    case_out["evidence_bundle"] = instance.evidence_bundle.model_dump()
    case_out["validation_report"] = instance.validation_report.model_dump()
    return case_out
