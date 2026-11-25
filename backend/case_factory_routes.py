"""Case Factory 2.0 FastAPI Router (Objectives 3–8).

Exposes institutional faculty endpoints for:
  - Versioned archetype & variation catalog discovery
  - Custom ClinicalCaseBlueprint authoring
  - Deterministic single & batch Draft candidate generation (NEVER auto-published)
  - Generation audit log & cryptographic replay verification
  - 17-dimension Medical Linter v2.0.0 validation
  - Side-by-side case comparison & exact/near-duplicate detection
  - Source provenance management & reviewer assignment
  - Institutional family-level archetype approval envelopes & family approval gate
  - Truthful coverage & governance analytics
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

import case_lifecycle
import clinical_rules
from generator import factory, medical_linter, variation

router = APIRouter(prefix="/api/case-factory", tags=["case-factory-v2"])


def _main():
    import main as main_mod
    return main_mod


def _actor(request: Request) -> dict[str, Any]:
    return _main().case_governance_actor(request)


def _db() -> sqlite3.Connection:
    c = _main().conn()
    case_lifecycle.init_case_lifecycle_schema(c)
    factory.init_case_factory_schema(c)
    return c


class GenerateCandidateRequest(BaseModel):
    archetype_id: str = Field(min_length=2, max_length=100)
    phenotype: str = Field(default="black-male", max_length=60)
    age: float | None = Field(default=None, gt=0, le=110)
    age_group: str | None = Field(default=None, max_length=40)
    biological_sex: str | None = Field(default=None, pattern=r"^(male|female)$")
    pregnancy_status: str = Field(default="not_pregnant", max_length=40)
    gestational_weeks: int | None = Field(default=None, ge=4, le=42)
    comorbidities: list[str] = Field(default_factory=list)
    allergy: str = Field(default="none", max_length=40)
    severity: str = Field(default="severe", max_length=30)
    presentation_variant: str = Field(default="classic", max_length=40)
    complications: list[str] = Field(default_factory=list)
    treatment_response: str = Field(default="standard_responder", max_length=40)
    progression_profile: str = Field(default="gradual_deterioration", max_length=40)
    resource_setting: str = Field(default="emergency_department", max_length=60)
    learner_level: str = Field(default="Clinical-year student", max_length=80)
    seed: str | None = Field(default=None, max_length=120)
    save_as_draft: bool = Field(default=True)


class BatchGenerateRequest(BaseModel):
    archetype_ids: list[str] = Field(min_length=1, max_length=60)
    count: int = Field(default=10, ge=1, le=100)
    base_seed: str | None = Field(default=None, max_length=120)
    severities: list[str] | None = None
    resource_settings: list[str] | None = None
    phenotypes: list[str] | None = None
    include_comorbidities: bool = True
    include_complications: bool = True
    include_allergies: bool = True
    save_as_drafts: bool = True


class BlueprintAuthorRequest(BaseModel):
    archetype_id: str = Field(min_length=2, max_length=80, pattern=r"^[a-z0-9_-]+$")
    archetype_version: str = Field(default="2.0.0", max_length=30)
    title: str = Field(min_length=4, max_length=180)
    specialty: str = Field(min_length=2, max_length=120)
    subspecialty: str = Field(default="", max_length=120)
    pathophysiology: str = Field(min_length=10, max_length=2000)
    guidelines: list[str] = Field(min_length=1)
    source_references: list[dict[str, Any]] = Field(default_factory=list)
    learning_objectives: list[str] = Field(min_length=1)
    typical_age_range: list[float] = Field(default_factory=lambda: [18, 75], min_length=2, max_length=2)
    variation_envelope: dict[str, Any] | None = None
    baseline_vitals_rules: dict[str, float]
    facts: dict[str, str]
    investigations_template: dict[str, dict[str, Any]]
    expected_differentials: list[str] = Field(min_length=2)
    expected_actions: list[str] = Field(min_length=2)
    critical_errors: list[str] = Field(min_length=1)


class ValidatePackageRequest(BaseModel):
    case: dict[str, Any]
    simulation_scenario: dict[str, Any] | None = None
    assessment_blueprint: dict[str, Any] | None = None
    evidence_bundle: dict[str, Any] | None = None
    strict_package: bool = True


class CompareCasesRequest(BaseModel):
    left_case_id: str = Field(min_length=1, max_length=120)
    right_case_id: str = Field(min_length=1, max_length=120)


class UpdateSourcesRequest(BaseModel):
    source_references: list[str] = Field(min_length=1)


class AssignReviewerRequest(BaseModel):
    reviewer_user_id: str = Field(min_length=1, max_length=120)
    reviewer_name: str = Field(min_length=2, max_length=120)


class ApproveFamilyEnvelopeRequest(BaseModel):
    archetype_id: str = Field(min_length=2, max_length=100)
    archetype_version: str | None = Field(default=None, max_length=30)
    permitted_envelope: dict[str, Any]
    approver_qualification: str = Field(min_length=3, max_length=200)
    approval_notes: str = Field(min_length=10, max_length=4000)
    review_expiry_date: str | None = Field(default=None, max_length=40)


class RevokeFamilyEnvelopeRequest(BaseModel):
    reason: str = Field(min_length=5, max_length=2000)


class FamilyApproveCaseRequest(BaseModel):
    approval_notes: str = Field(default="", max_length=2000)


@router.get("/catalog")
def get_case_factory_catalog(request: Request):
    """Return versioned archetypes, variation dimensions, compatibility options, and institutional family approvals."""
    actor = _actor(request)
    c = _db()
    try:
        archs = factory.load_archetypes(db=c, institution_id=actor["institution_id"])
        families = case_lifecycle.list_approved_archetype_families(c, institution_id=actor["institution_id"])
        active_fam_map = {
            f["archetype_id"]: f for f in families if f["status"] == "active" and not f["expired"]
        }
        archetype_list = []
        for aid, a in sorted(archs.items()):
            bp = factory.build_blueprint_model(a)
            fam = active_fam_map.get(aid)
            archetype_list.append(
                {
                    "blueprint_id": bp.blueprint_id,
                    "archetype_id": bp.archetype_id,
                    "archetype_version": bp.archetype_version,
                    "source_origin": a.get("source_origin", "builtin_archetype"),
                    "title": bp.title,
                    "specialty": bp.specialty,
                    "subspecialty": bp.subspecialty,
                    "pathophysiology": bp.pathophysiology,
                    "guidelines": bp.guidelines,
                    "source_references": bp.source_references,
                    "learning_objectives": bp.learning_objectives,
                    "baseline_vitals_rules": bp.baseline_vitals_rules,
                    "variation_envelope": bp.variation_envelope.model_dump(),
                    "family_approval": fam,
                }
            )
        return {
            "generator_version": factory.GENERATOR_VERSION,
            "ruleset_version": clinical_rules.RULES_VERSION,
            "linter_version": medical_linter.LINTER_VERSION,
            "archetypes": archetype_list,
            "variation_dimensions": {
                "age_groups": {k: {"label": v["label"], "age_range": list(v["age_range"]), "is_pediatric": v["is_pediatric"]} for k, v in variation.AGE_GROUP_SPECS.items()},
                "phenotypes": {k: {"biological_sex": v["biological_sex"], "fitzpatrick_type": v["fitzpatrick_type"], "appearance_desc": v["appearance_desc"]} for k, v in variation.DEMOGRAPHIC_PROFILES.items()},
                "pregnancy_statuses": ["not_pregnant", "first_trimester", "second_trimester", "third_trimester", "postpartum"],
                "comorbidities": {k: {"label": v["label"], "min_age": v.get("min_age", 0), "requires_sex": v.get("requires_sex")} for k, v in variation.COMORBIDITY_SPECS.items()},
                "allergies": list(variation.ALLERGY_PROFILES.keys()),
                "severities": list(variation.SEVERITY_MODIFIERS.keys()),
                "presentations": {k: {"label": v["label"], "min_age": v.get("min_age", 0)} for k, v in variation.PRESENTATION_MODIFIERS.items()},
                "complications": {k: {"label": v["label"], "compatible_archetypes": v["compatible_archetypes"]} for k, v in variation.COMPLICATION_SPECS.items()},
                "treatment_responses": list(variation.TREATMENT_RESPONSE_SCALES.keys()),
                "progression_profiles": list(variation.PROGRESSION_TIMING_SCALES.keys()),
                "resource_settings": {k: {"label": v["label"], "transfer_required": v["transfer_required"]} for k, v in variation.RESOURCE_SETTING_SPECS.items()},
            },
            "approved_families": families,
        }
    finally:
        c.close()


@router.post("/blueprints")
def author_custom_blueprint(body: BlueprintAuthorRequest, request: Request):
    """Author or update an institutional ClinicalCaseBlueprint in the Case Factory 2.0 catalog."""
    actor = _actor(request)
    c = _db()
    try:
        payload = body.model_dump()
        payload["blueprint_id"] = f"bp-{actor['institution_id']}-{body.archetype_id}"
        if not payload.get("source_references"):
            payload["source_references"] = [{"title": g, "authority": g.split(" ")[0], "year": "2024"} for g in body.guidelines]
        normalized = factory._ensure_archetype_defaults(payload)
        bp = factory.build_blueprint_model(normalized)
        c_hash = factory.sha256_digest(normalized)
        now_str = case_lifecycle.utc_now()
        c.execute(
            """INSERT OR REPLACE INTO custom_blueprints(
                 blueprint_id, institution_id, archetype_id, archetype_version, title, specialty,
                 payload_json, content_hash, author_user_id, author_name, created_at, updated_at
               ) VALUES(?,?,?,?,?,?,?,?,?,?,COALESCE((SELECT created_at FROM custom_blueprints WHERE blueprint_id=? AND institution_id=?), ?),?)""",
            (
                bp.blueprint_id, actor["institution_id"], bp.archetype_id, bp.archetype_version,
                bp.title, bp.specialty, factory.canonical_json(normalized), c_hash,
                actor["user_id"], actor["display_name"],
                bp.blueprint_id, actor["institution_id"], now_str, now_str,
            ),
        )
        c.commit()
        return {"blueprint": bp.model_dump(), "content_hash": c_hash}
    finally:
        c.close()


@router.post("/generate")
def generate_candidate(body: GenerateCandidateRequest, request: Request):
    """Deterministically generate a complete Case Factory 2.0 Draft candidate package (NEVER auto-published)."""
    actor = _actor(request)
    inst_id = actor["institution_id"]
    c = _db()
    try:
        archs = factory.load_archetypes(db=c, institution_id=inst_id)
        if body.archetype_id not in archs:
            raise HTTPException(404, f"Unknown archetype '{body.archetype_id}'.")
        arch_ver = str(archs[body.archetype_id].get("archetype_version", "2.0.0"))
        active_fam = case_lifecycle.get_active_approved_family(
            c, institution_id=inst_id, archetype_id=body.archetype_id, archetype_version=arch_ver
        )
        try:
            instance = factory.generate_case_package(
                archetype_id=body.archetype_id,
                phenotype=body.phenotype,
                age=body.age,
                age_group=body.age_group,
                biological_sex=body.biological_sex,
                pregnancy_status=body.pregnancy_status,
                gestational_weeks=body.gestational_weeks,
                comorbidities=body.comorbidities,
                allergy=body.allergy,
                severity=body.severity,
                presentation_variant=body.presentation_variant,
                complications=body.complications,
                treatment_response=body.treatment_response,
                progression_profile=body.progression_profile,
                resource_setting=body.resource_setting,
                learner_level=body.learner_level,
                seed=body.seed,
                archetypes=archs,
                approved_family=active_fam,
                raise_on_lint_error=False,
            )
        except ValueError as exc:
            op_id = factory.record_generation_operation(
                c,
                institution_id=inst_id,
                actor=actor,
                archetype_id=body.archetype_id,
                archetype_version=arch_ver,
                seed=body.seed or "",
                input_parameters=body.model_dump(),
                failure_reason=str(exc),
            )
            c.commit()
            raise HTTPException(422, detail={"message": str(exc), "generation_id": op_id})

        op_id = factory.record_generation_operation(
            c, institution_id=inst_id, actor=actor, instance=instance
        )
        lifecycle_rec = None
        if body.save_as_draft:
            lifecycle_rec = case_lifecycle.author_case_draft(
                c,
                actor=actor,
                case_payload=instance.case,
                change_notes=f"Generated via Case Factory 2.0 (seed={instance.generation_metadata.seed}, op={op_id})",
                simulation_scenario=instance.simulation_scenario.model_dump(),
                validation_report=instance.validation_report.model_dump(),
                source_mode="procedural_factory_v2",
                generation_id=op_id,
                within_approved_envelope=instance.generation_metadata.within_approved_envelope,
                approved_family_id=instance.generation_metadata.approved_family_id,
            )
        c.commit()
        return {
            "generation_id": op_id,
            "lifecycle_status": "draft",
            "saved_to_drafts": body.save_as_draft,
            "instance": instance.model_dump(),
            "lifecycle_record": lifecycle_rec,
        }
    finally:
        c.close()


@router.post("/generate-batch")
def generate_batch_candidates_endpoint(body: BatchGenerateRequest, request: Request):
    """Generate a deterministic batch of Draft candidates across a compatible variation matrix (NEVER auto-published)."""
    actor = _actor(request)
    inst_id = actor["institution_id"]
    c = _db()
    try:
        archs = factory.load_archetypes(db=c, institution_id=inst_id)
        fams_by_arch = {}
        for aid in body.archetype_ids:
            if aid in archs:
                aver = str(archs[aid].get("archetype_version", "2.0.0"))
                fam = case_lifecycle.get_active_approved_family(c, institution_id=inst_id, archetype_id=aid, archetype_version=aver)
                if fam:
                    fams_by_arch[aid] = fam

        batch = factory.generate_batch_candidates(
            archetype_ids=body.archetype_ids,
            count=body.count,
            base_seed=body.base_seed,
            severities=body.severities,
            resource_settings=body.resource_settings,
            phenotypes=body.phenotypes,
            include_comorbidities=body.include_comorbidities,
            include_complications=body.include_complications,
            include_allergies=body.include_allergies,
            archetypes=archs,
            approved_families_by_arch=fams_by_arch,
        )

        saved_items: list[dict[str, Any]] = []
        for inst in batch["candidates"]:
            op_id = factory.record_generation_operation(
                c, institution_id=inst_id, actor=actor, instance=inst, batch_id=batch["batch_id"]
            )
            if body.save_as_drafts:
                case_lifecycle.author_case_draft(
                    c,
                    actor=actor,
                    case_payload=inst.case,
                    change_notes=f"Batch candidate {batch['batch_id']} (seed={inst.generation_metadata.seed})",
                    simulation_scenario=inst.simulation_scenario.model_dump(),
                    validation_report=inst.validation_report.model_dump(),
                    source_mode="procedural_factory_v2",
                    generation_id=op_id,
                    within_approved_envelope=inst.generation_metadata.within_approved_envelope,
                    approved_family_id=inst.generation_metadata.approved_family_id,
                )
            saved_items.append(
                {
                    "generation_id": op_id,
                    "case_id": inst.case_id,
                    "title": inst.case["title"],
                    "archetype_id": inst.generation_metadata.archetype_id,
                    "seed": inst.generation_metadata.seed,
                    "package_content_hash": inst.generation_metadata.package_content_hash,
                    "clinical_fingerprint": inst.generation_metadata.clinical_fingerprint,
                    "lifecycle_status": "draft",
                    "linter_passed": inst.validation_report.passed,
                    "error_count": inst.validation_report.summary.get("error", 0),
                    "warning_count": inst.validation_report.summary.get("warning", 0),
                    "within_approved_envelope": inst.generation_metadata.within_approved_envelope,
                    "patient_variant": inst.patient_variant.model_dump(),
                }
            )
        for rej in batch["rejected_attempts"]:
            factory.record_generation_operation(
                c,
                institution_id=inst_id,
                actor=actor,
                batch_id=batch["batch_id"],
                archetype_id=rej.get("archetype_id", ""),
                seed=rej.get("seed", ""),
                input_parameters=rej,
                failure_reason=rej.get("reason", "Rejected"),
            )
        c.commit()
        return {
            "batch_id": batch["batch_id"],
            "batch_seed": batch["batch_seed"],
            "requested_count": batch["requested_count"],
            "generated_count": batch["generated_count"],
            "validated_count": batch["validated_count"],
            "failed_lint_count": batch["failed_lint_count"],
            "rejected_incompatible_count": batch["rejected_incompatible_count"],
            "lifecycle_notice": batch["lifecycle_notice"],
            "candidates": saved_items,
            "rejected_attempts": batch["rejected_attempts"],
        }
    finally:
        c.close()


@router.get("/operations")
def list_generation_operations(request: Request, failed_only: bool = False, limit: int = 100):
    """List recorded Case Factory 2.0 generation operations (including failed-case review queue)."""
    actor = _actor(request)
    c = _db()
    try:
        lim = max(1, min(250, limit))
        if failed_only:
            rows = c.execute(
                """SELECT * FROM case_generation_operations
                   WHERE institution_id=? AND (linter_passed=0 OR status='rejected_incompatible')
                   ORDER BY created_at DESC LIMIT ?""",
                (actor["institution_id"], lim),
            ).fetchall()
        else:
            rows = c.execute(
                """SELECT * FROM case_generation_operations
                   WHERE institution_id=? ORDER BY created_at DESC LIMIT ?""",
                (actor["institution_id"], lim),
            ).fetchall()
        items = []
        for r in rows:
            items.append(
                {
                    "generation_id": r["generation_id"],
                    "batch_id": r["batch_id"],
                    "actor_name": r["actor_name"],
                    "source_mode": r["source_mode"],
                    "archetype_id": r["archetype_id"],
                    "archetype_version": r["archetype_version"],
                    "generator_version": r["generator_version"],
                    "ruleset_version": r["ruleset_version"],
                    "linter_version": r["linter_version"],
                    "seed": r["seed"],
                    "case_id": r["case_id"],
                    "package_content_hash": r["package_content_hash"],
                    "clinical_fingerprint": r["clinical_fingerprint"],
                    "linter_passed": bool(r["linter_passed"]),
                    "error_count": r["error_count"],
                    "warning_count": r["warning_count"],
                    "within_approved_envelope": bool(r["within_approved_envelope"]),
                    "approved_family_id": r["approved_family_id"],
                    "status": r["status"],
                    "failure_reason": r["failure_reason"],
                    "validation_report": json.loads(r["validation_report_json"] or "{}"),
                    "created_at": r["created_at"],
                }
            )
        return {"operations": items, "total": len(items)}
    finally:
        c.close()


@router.post("/operations/{generation_id}/replay")
def replay_generation_endpoint(generation_id: str, request: Request):
    """Replay a recorded generation operation from its stored seed & parameters and verify cryptographic hash identity."""
    actor = _actor(request)
    c = _db()
    try:
        return factory.replay_generation_operation(
            c, generation_id=generation_id, institution_id=actor["institution_id"]
        )
    except LookupError as exc:
        raise HTTPException(404, str(exc))
    finally:
        c.close()


@router.post("/validate")
def validate_case_package_endpoint(body: ValidatePackageRequest, request: Request):
    """Run the 17-dimension Medical Linter v2.0.0 over any case and simulation package."""
    _actor(request)
    return medical_linter.lint_case_package(
        body.case,
        scenario=body.simulation_scenario,
        assessment=body.assessment_blueprint,
        evidence=body.evidence_bundle,
        strict_package=body.strict_package,
    )


def _lookup_case_and_scenario(c: sqlite3.Connection, case_id: str, institution_id: str) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    row = c.execute(
        "SELECT payload_json, simulation_scenario_json FROM clinical_cases WHERE case_id=? AND institution_id=?",
        (case_id, institution_id),
    ).fetchone()
    if row:
        case_d = json.loads(row["payload_json"])
        scn_d = json.loads(row["simulation_scenario_json"]) if row["simulation_scenario_json"] else case_d.get("simulation_scenario")
        return case_d, scn_d
    main_mod = _main()
    if case_id in main_mod.CASES:
        import simulation
        return main_mod.CASES[case_id], simulation.load_scenarios().get(case_id)
    return None, None


@router.post("/compare")
def compare_cases_endpoint(body: CompareCasesRequest, request: Request):
    """Compare any two cases (managed candidates, drafts, published, or reference cases) side by side."""
    actor = _actor(request)
    c = _db()
    try:
        left_case, left_scn = _lookup_case_and_scenario(c, body.left_case_id, actor["institution_id"])
        right_case, right_scn = _lookup_case_and_scenario(c, body.right_case_id, actor["institution_id"])
        if not left_case:
            raise HTTPException(404, f"Left case '{body.left_case_id}' not found.")
        if not right_case:
            raise HTTPException(404, f"Right case '{body.right_case_id}' not found.")
        return factory.compare_cases(left_case, right_case, left_scn, right_scn)
    finally:
        c.close()


@router.get("/duplicates")
def detect_duplicates_endpoint(request: Request):
    """Scan all managed institutional cases for exact SHA-256 duplicates and near-duplicate clinical fingerprints."""
    actor = _actor(request)
    c = _db()
    try:
        managed = case_lifecycle.list_managed_cases(c, institution_id=actor["institution_id"])
        return factory.detect_duplicates(managed)
    finally:
        c.close()


@router.post("/cases/{case_id}/sources")
def update_case_sources_endpoint(case_id: str, body: UpdateSourcesRequest, request: Request):
    actor = _actor(request)
    c = _db()
    try:
        rec = case_lifecycle.update_case_sources(
            c, actor=actor, case_id=case_id, source_references=body.source_references
        )
        c.commit()
        return rec
    except LookupError as exc:
        raise HTTPException(404, str(exc))
    except case_lifecycle.CaseLifecycleError as exc:
        raise HTTPException(422, str(exc))
    finally:
        c.close()


@router.post("/cases/{case_id}/assign-reviewer")
def assign_case_reviewer_endpoint(case_id: str, body: AssignReviewerRequest, request: Request):
    actor = _actor(request)
    c = _db()
    try:
        rec = case_lifecycle.assign_case_reviewer(
            c,
            actor=actor,
            case_id=case_id,
            reviewer_user_id=body.reviewer_user_id,
            reviewer_name=body.reviewer_name,
        )
        c.commit()
        return rec
    except LookupError as exc:
        raise HTTPException(404, str(exc))
    except case_lifecycle.CasePermissionError as exc:
        raise HTTPException(403, str(exc))
    except case_lifecycle.CaseLifecycleError as exc:
        raise HTTPException(422, str(exc))
    finally:
        c.close()


@router.get("/families")
def list_approved_families_endpoint(request: Request):
    actor = _actor(request)
    c = _db()
    try:
        fams = case_lifecycle.list_approved_archetype_families(c, institution_id=actor["institution_id"])
        return {"families": fams, "total": len(fams)}
    finally:
        c.close()


@router.post("/families/approve")
def approve_family_envelope_endpoint(body: ApproveFamilyEnvelopeRequest, request: Request):
    """Approve an archetype and its institutional permitted variation envelope for family-level governance."""
    actor = _actor(request)
    c = _db()
    try:
        archs = factory.load_archetypes(db=c, institution_id=actor["institution_id"])
        if body.archetype_id not in archs:
            raise HTTPException(404, f"Unknown archetype '{body.archetype_id}'.")
        arch = dict(archs[body.archetype_id])
        if body.archetype_version:
            arch["archetype_version"] = body.archetype_version
        fam = case_lifecycle.approve_archetype_family(
            c,
            actor=actor,
            archetype=arch,
            permitted_envelope=body.permitted_envelope,
            approver_qualification=body.approver_qualification,
            approval_notes=body.approval_notes,
            review_expiry_date=body.review_expiry_date,
        )
        c.commit()
        return fam
    except case_lifecycle.CasePermissionError as exc:
        raise HTTPException(403, str(exc))
    except case_lifecycle.CaseLifecycleError as exc:
        raise HTTPException(422, str(exc))
    finally:
        c.close()


@router.post("/families/{family_id}/revoke")
def revoke_family_envelope_endpoint(family_id: str, body: RevokeFamilyEnvelopeRequest, request: Request):
    actor = _actor(request)
    c = _db()
    try:
        res = case_lifecycle.revoke_archetype_family(
            c, actor=actor, family_id=family_id, reason=body.reason
        )
        c.commit()
        return res
    except LookupError as exc:
        raise HTTPException(404, str(exc))
    finally:
        c.close()


@router.post("/cases/{case_id}/family-approve")
def family_approve_case_endpoint(case_id: str, body: FamilyApproveCaseRequest, request: Request):
    """Apply family-level approval ONLY if the candidate lies strictly inside an active institutional family envelope."""
    actor = _actor(request)
    c = _db()
    try:
        rec = case_lifecycle.approve_case_via_family_envelope(
            c, actor=actor, case_id=case_id, approval_notes=body.approval_notes
        )
        c.commit()
        return rec
    except LookupError as exc:
        raise HTTPException(404, str(exc))
    except case_lifecycle.CasePermissionError as exc:
        raise HTTPException(403, str(exc))
    except case_lifecycle.CaseLifecycleError as exc:
        raise HTTPException(422, str(exc))
    finally:
        c.close()


@router.get("/analytics")
def get_case_factory_analytics_endpoint(request: Request):
    """Return truthful coverage & governance analytics separating candidates, validated, family-approved, reviewed, and published cases."""
    actor = _actor(request)
    c = _db()
    try:
        return case_lifecycle.get_case_factory_analytics(
            c, institution_id=actor["institution_id"], builtin_cases=_main().CASES
        )
    finally:
        c.close()
