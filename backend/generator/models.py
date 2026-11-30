"""Canonical Case Factory 2.0 Domain Models (Objective 3 & Objective 4).

Separates:
  - ClinicalCaseBlueprint
  - PatientVariant
  - SimulationScenario
  - AssessmentBlueprint
  - EvidenceBundle
  - GeneratedCaseInstance

A GeneratedCaseInstance always packages a complete clinical case alongside its
corresponding SimulationScenario, AssessmentBlueprint, EvidenceBundle,
reproducible GenerationMetadata, and structured ValidationReport.
"""
from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field


SeverityTier = Literal["mild", "moderate", "severe", "critical"]
AgeGroup = Literal[
    "neonate",
    "infant",
    "toddler",
    "preschool",
    "school_age",
    "adolescent",
    "young_adult",
    "middle_adult",
    "older_adult",
    "geriatric",
]
BiologicalSex = Literal["male", "female"]
PregnancyStatus = Literal[
    "not_pregnant",
    "first_trimester",
    "second_trimester",
    "third_trimester",
    "postpartum",
]
PresentationVariant = Literal[
    "classic",
    "atypical",
    "late_presentation",
    "masked_elderly",
    "decompensated",
]
TreatmentResponseProfile = Literal[
    "rapid_responder",
    "standard_responder",
    "partial_responder",
    "refractory",
]
ProgressionProfile = Literal[
    "stable",
    "gradual_deterioration",
    "rapid_deterioration",
    "biphasic",
]
ResourceSetting = Literal[
    "tertiary_icu",
    "emergency_department",
    "district_hospital",
    "primary_health_centre",
    "rural_clinic",
]
FindingSeverity = Literal["error", "warning", "info"]


class VariationEnvelope(BaseModel):
    """Permitted variation space for a clinical case blueprint / archetype family."""

    allowed_age_groups: list[AgeGroup] = Field(default_factory=lambda: ["young_adult", "middle_adult", "older_adult"])
    min_age_years: float = 18.0
    max_age_years: float = 85.0
    allowed_sexes: list[BiologicalSex] = Field(default_factory=lambda: ["male", "female"])
    pregnancy_allowed: bool = True
    pregnancy_required: bool = False
    allowed_pregnancy_statuses: list[PregnancyStatus] = Field(
        default_factory=lambda: ["not_pregnant", "first_trimester", "second_trimester", "third_trimester", "postpartum"]
    )
    allowed_phenotypes: list[str] = Field(default_factory=list)
    allowed_comorbidities: list[str] = Field(default_factory=list)
    allowed_severities: list[SeverityTier] = Field(default_factory=lambda: ["moderate", "severe", "critical"])
    allowed_presentations: list[PresentationVariant] = Field(
        default_factory=lambda: ["classic", "atypical", "late_presentation", "masked_elderly", "decompensated"]
    )
    allowed_complications: list[str] = Field(default_factory=list)
    allowed_treatment_responses: list[TreatmentResponseProfile] = Field(
        default_factory=lambda: ["rapid_responder", "standard_responder", "partial_responder", "refractory"]
    )
    allowed_progressions: list[ProgressionProfile] = Field(
        default_factory=lambda: ["stable", "gradual_deterioration", "rapid_deterioration", "biphasic"]
    )
    allowed_resource_settings: list[ResourceSetting] = Field(
        default_factory=lambda: [
            "tertiary_icu",
            "emergency_department",
            "district_hospital",
            "primary_health_centre",
            "rural_clinic",
        ]
    )


class ClinicalCaseBlueprint(BaseModel):
    """Canonical clinical archetype/blueprint independent of patient demographics or instance state."""

    blueprint_id: str
    archetype_id: str
    archetype_version: str = "2.0.0"
    title: str
    specialty: str
    subspecialty: str = ""
    pathophysiology: str
    learner_levels: list[str] = Field(
        default_factory=lambda: ["Clinical-year student", "Intern / FY1", "Resident / Registrar"]
    )
    learning_objectives: list[str] = Field(default_factory=list)
    variation_envelope: VariationEnvelope = Field(default_factory=VariationEnvelope)
    baseline_vitals_rules: dict[str, float] = Field(default_factory=dict)
    facts_template: dict[str, str] = Field(default_factory=dict)
    investigations_template: dict[str, dict[str, Any]] = Field(default_factory=dict)
    differential_pool: list[str] = Field(default_factory=list)
    expected_actions_template: list[str] = Field(default_factory=list)
    critical_errors_template: list[str] = Field(default_factory=list)
    simulation_template: dict[str, Any] = Field(default_factory=dict)
    guidelines: list[str] = Field(default_factory=list)
    source_references: list[dict[str, Any]] = Field(default_factory=list)
    status: str = "active"


class StructuredAllergy(BaseModel):
    substance: str
    classes: list[str] = Field(default_factory=list)
    reaction: str | None = None
    source: str = "patient wristband and documented history"
    review_status: str = "DRAFT - generated candidate; requires clinical review"


class PatientVariant(BaseModel):
    """Specific synthetic patient presentation & clinical variation parameters."""

    variant_id: str
    patient_name: str
    age_years: float
    age_display: str
    age_group: AgeGroup
    biological_sex: BiologicalSex
    sex_label: str
    pronouns: list[str] = Field(default_factory=lambda: ["they", "them", "their"])
    pregnancy_status: PregnancyStatus = "not_pregnant"
    gestational_weeks: int | None = None
    weight_kg: float
    phenotype_id: str
    fitzpatrick_type: str
    appearance_description: str
    cyanosis_and_perfusion_sign: str
    comorbidities: list[str] = Field(default_factory=list)
    allergies: list[StructuredAllergy] = Field(default_factory=list)
    severity: SeverityTier = "severe"
    presentation_variant: PresentationVariant = "classic"
    complications: list[str] = Field(default_factory=list)
    treatment_response: TreatmentResponseProfile = "standard_responder"
    progression_profile: ProgressionProfile = "gradual_deterioration"
    resource_setting: ResourceSetting = "emergency_department"
    learner_level: str = "Clinical-year student"
    egfr_ml_min: int | None = None


class ScenarioBranch(BaseModel):
    """Explicit reachable clinical state transition node in the physiological scenario."""

    branch_id: str
    label: str
    trigger: str
    from_state: str
    to_state: str
    required_interventions: list[str] = Field(default_factory=list)
    reachable: bool = True


class SimulationScenario(BaseModel):
    """Authoritative runtime physiological & examination scenario paired 1:1 with a case."""

    scenario_id: str
    case_id: str
    scenario_schema_version: str = "2.0.0"
    review_status: str = (
        "DRAFT CANDIDATE — Generated by Case Factory 2.0. Requires qualified clinical review "
        "or institutional approved family-envelope verification before learner publication."
    )
    patient: dict[str, Any] = Field(default_factory=dict)
    action_minutes: dict[str, float] = Field(
        default_factory=lambda: {"chat": 0.5, "investigation": 2.0, "examine": 1.0, "intervene": 1.0}
    )
    baseline: dict[str, float] = Field(default_factory=dict)
    deterioration: list[dict[str, Any]] = Field(default_factory=list)
    interventions: dict[str, dict[str, Any]] = Field(default_factory=dict)
    measures: dict[str, str] = Field(
        default_factory=lambda: {
            "spo2": "Oxygen saturation",
            "rr": "Respiratory rate",
            "hr": "Pulse",
            "bp": "Blood pressure",
            "temp": "Temperature",
            "all": "Complete bedside vital signs",
        }
    )
    findings: dict[str, str] = Field(default_factory=dict)
    rules: list[dict[str, Any]] = Field(default_factory=list)
    branches: list[ScenarioBranch] = Field(default_factory=list)


class AssessmentDomain(BaseModel):
    domain_id: str
    title: str
    criteria: str
    max_points: int


class AssessmentBlueprint(BaseModel):
    """Structured OSCE / clinical reasoning rubric paired with the case."""

    rubric_version: str = "cf2-rubric-2.0.0"
    case_id: str
    learner_level: str
    learning_objectives: list[str] = Field(default_factory=list)
    expected_differentials: list[str] = Field(default_factory=list)
    expected_actions: list[str] = Field(default_factory=list)
    critical_errors: list[str] = Field(default_factory=list)
    domains: list[AssessmentDomain] = Field(default_factory=list)
    pass_threshold: int = 70
    critical_fail_rules: list[str] = Field(default_factory=list)
    debrief_points: list[str] = Field(default_factory=list)


class SourceReference(BaseModel):
    title: str
    authority: str = ""
    year: str = ""
    url: str = ""
    identifier: str = ""
    verification_status: str = "guideline_lead_requires_faculty_verification"


class EvidenceBundle(BaseModel):
    """Clinical guideline provenance and faculty verification checklist."""

    bundle_id: str
    guidelines: list[str] = Field(default_factory=list)
    source_references: list[SourceReference] = Field(default_factory=list)
    clinical_rationale: str = ""
    provenance_summary: str = ""
    uncertainties_for_review: list[str] = Field(default_factory=list)


class ValidationFinding(BaseModel):
    rule_id: str
    category: str
    severity: FindingSeverity
    field: str = ""
    message: str
    explanation: str = ""
    actual: Any = None
    expected: Any = None


class ValidationReport(BaseModel):
    linter_version: str
    ruleset_version: str
    passed: bool
    clinical_validity_disclaimer: str = (
        "Automated linting verifies structural, mathematical, and rule-based plausibility only. "
        "Passing the linter is NOT proof of clinical validity and does not substitute for qualified clinical review."
    )
    summary: dict[str, int] = Field(default_factory=lambda: {"error": 0, "warning": 0, "info": 0, "total": 0})
    findings: list[ValidationFinding] = Field(default_factory=list)


class GenerationMetadata(BaseModel):
    """Complete deterministic provenance for reproducible replay & audit."""

    generation_id: str
    seed: str
    generator_version: str
    archetype_id: str
    archetype_version: str
    ruleset_version: str
    linter_version: str
    source_mode: Literal["procedural_factory_v2", "ai_assisted_draft"] = "procedural_factory_v2"
    input_parameters: dict[str, Any] = Field(default_factory=dict)
    input_parameters_hash: str
    case_content_hash: str
    scenario_content_hash: str
    assessment_content_hash: str
    evidence_content_hash: str
    package_content_hash: str
    clinical_fingerprint: str
    within_approved_envelope: bool = False
    approved_family_id: str | None = None
    envelope_deviations: list[str] = Field(default_factory=list)
    generated_at: str


class GeneratedCaseInstance(BaseModel):
    """Complete atomic Case Factory 2.0 deliverable entering Draft governance state."""

    instance_id: str
    case_id: str
    lifecycle_status: Literal["draft"] = "draft"
    case: dict[str, Any]
    blueprint_summary: dict[str, Any]
    patient_variant: PatientVariant
    simulation_scenario: SimulationScenario
    assessment_blueprint: AssessmentBlueprint
    evidence_bundle: EvidenceBundle
    generation_metadata: GenerationMetadata
    validation_report: ValidationReport
