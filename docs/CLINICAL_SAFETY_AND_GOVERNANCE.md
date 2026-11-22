# Clinical Safety and Governance

> Bestie Virtual Teaching Hospital is an **educational simulation** using **fictional patients and synthetic records**.
> It is not clinical decision support, not a medical device, and not a replacement for supervised clinical training,
> clinical judgement or real patient care.

## 1. Current validation status (honest statement)

| Item | Status | Evidence |
|---|---|---|
| Clinical content reviewed by a qualified clinician | **NOT DONE** | No signed review record exists in the repository. Scenario JSON files carry `review_status` text; `respiratory-severe-001` explicitly says "DRAFT - NOT REVIEWED". |
| Rubric / scoring validity | **NOT VALIDATED** | Reports are labelled `formative_unvalidated`. |
| Kinyarwanda / French dialogue | **Does not exist** | English only today. Any future Kinyarwanda text is DRAFT until native-speaker + clinician review. |
| Institutional / ethics approval | **NONE** | See `docs/INSTITUTIONAL_APPROVAL_PACK.md` (template). |
| External security assessment | **NOT PERFORMED** | See `docs/EXTERNAL_SECURITY_ASSESSMENT.md` (template). |

Nothing in this programme may be described as clinically validated, institutionally approved or production-ready
until the corresponding evidence is recorded here with names, dates and scope.

## 2. Engineering rules that protect clinical truth

1. **LLM output is never clinical truth.** It may phrase dialogue; it may not set vitals, findings, results, allergies,
   or declare improvement. Truth comes from scenario data + deterministic engines + the event log.
2. **Single source per fact.** Allergies live in structured form (`scenario.patient.allergies`, read via
   `clinical_rules.documented_allergies`). Free-text history cannot create or remove an allergy.
3. **Refusals are recorded.** A clinical action refused by rule validation changes no physiology and is written as a
   `sim_intervene_rejected` event, surfaced in the debrief as a patient-safety flag.
4. **No silent mock success.** When a backend operation fails, the client shows the error. Fallback dialogue/agents are
   labelled as deterministic fallbacks.
5. **Hidden case data is protected.** Learner-facing responses must not contain diagnosis, rubric or scoring
   (covered by existing exam-confidentiality tests; extend to every new route).
6. **Fictional data only.** No real patient records, photographs or voices; no real data to external AI services.

## 3. Clinical content lifecycle (target)

`Draft → Clinical Review → Approved → Published → Retired`

Every case/scenario must carry: author, clinical reviewer (name, qualification), review date + expiry, version,
content hash, references, validation status. AI-generated content is created as Draft and cannot be published without
a human reviewer. The existing `approve-and-publish` educator endpoint is an *educator attestation*, not independent
clinical certification (as already stated in `RELEASE_STATUS.md`).

## 4. Safety rules authored in this programme (all DRAFT)

| Rule id | Scenario | Rule | Author | Review |
|---|---|---|---|---|
| `antibiotics:allergy-unspecified-agent` | `respiratory-severe-001` | An unspecified empiric antibiotic cannot be given when a penicillin allergy is documented; a named agent must be ordered through the pharmacy path where the allergy check applies. | Engineering (mechanism test only) | **Pending clinical review** |

The *existence* of the mechanism is engineering; the *content* (which classes, which cross-reactivities, what is
acceptable) must be set by qualified clinicians. Penicillin allergy entry in the scenario is a fictional teaching fact.

## 5. Open clinical risks

* Physiology parameters in every scenario are placeholders pending faculty confirmation.
* Generic interventions (`fluids`, `antibiotics`, …) are abstractions; real dosing/agent choice rules are not modelled.
* Assessment is keyword-based and can mis-score; must not be used for progression, licensing or high-stakes decisions.
* The patient can say things in fallback dialogue that are not in the structured case (TD-04).
* Synthetic imaging is schematic, not diagnostic-quality.

## 6. Required sign-offs before any pilot

Named clinician reviewer(s) per case; native-speaker reviewer per language; data-protection determination; security
assessment; accessibility review; institutional approval. Record each as a dated, linked artefact in
`docs/clinical-review/` (to be created when the first review occurs — do not pre-create empty "approved" records).
