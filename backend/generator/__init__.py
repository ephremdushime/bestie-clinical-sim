"""Bestie Virtual Teaching Hospital — Case Factory 2.0 package.

Separates ClinicalCaseBlueprint, PatientVariant, SimulationScenario,
AssessmentBlueprint, EvidenceBundle, and GeneratedCaseInstance with
deterministic seeded generation, expanded medical linting, clinical
variation compatibility constraints, and institutional governance integration.
"""
from __future__ import annotations

from . import compiler, factory, medical_linter, models, variation

__all__ = ["compiler", "factory", "medical_linter", "models", "variation"]
