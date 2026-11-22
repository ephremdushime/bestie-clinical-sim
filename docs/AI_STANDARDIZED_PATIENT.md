# AI Standardized Patient Engine (`docs/AI_STANDARDIZED_PATIENT.md`)

**Project:** Bestie Virtual Teaching Hospital  
**Phase:** Phase 3 — AI Standardized Patient Engine (Part V Section 7 & Part XII Section 19.3)  
**Branch:** `feature/virtual-teaching-hospital`  
**Status:** Implemented & Verified (`6/6` backend pytest tests in `tests/test_patient_engine.py` + `29/29` frontend unit tests passing)

---

## 1. Architectural Principles

In accordance with **Part I Section 3** ("Separate AI-generated dialogue from clinical truth. Never allow an LLM to arbitrarily modify patient physiology, laboratory results, examination findings or clinical outcomes") and **Part V Section 7**, the AI Standardized Patient Engine ([`backend/patient_engine.py`](file:///c:/Users/ephre/OneDrive/Bestie-clinical%20Sim/bestie-clinical-sim/backend/patient_engine.py)) operates as a strictly bounded clinical communication layer:

1. **Read-Only Access to Authoritative Clinical Truth:**
   - The dialogue engine reads pinned case facts (`case['facts']`, `case['age']`, `case['sex']`, `clinical_rules.documented_allergies`) and the replayed physiological state (`sim_state['vitals']`, `sim_state['status']`, `sim_state['done_interventions']`).
   - It **never** mutates vital signs, physical examination findings, or investigation results.
2. **Strict Five-Tier Disclosure Model:**
   - `spontaneous`: Chief complaint and initial presenting distress (disclosed in the opening statement or broad greeting).
   - `when_asked`: 20 structured clinical history domains (`identity`, `age`, `onset`, `pain_location`, `pain_character`, `pain_severity`, `pain_aggravating`, `pain_radiation`, `respiratory_sputum`, `hemoptysis`, `dyspnoea`, `fever_rigors`, `travel_epidemiology`, `past_medical_history`, `medications`, `allergies`, `smoking`, `alcohol`, `social_family`, `ice_concerns`, `treatment_response`, `physical_compliance`). Disclosed only when the learner asks the corresponding question.
   - `exam_only`: Objective physical examination signs, raw vital-sign telemetry numbers, and laboratory/imaging results. When asked for exact numbers or lab results, the patient replies in first person describing subjective symptoms and directs the learner to perform a bedside examination, check the monitor, or order investigations (resolving `TD-04`).
   - `unknown_fact`: Unconfigured or obscure questions outside the case specification. The patient expresses honest uncertainty (`"I'm really not sure about that, doctor—I don't have that information"`) rather than fabricating facts.
   - `hidden_confidential`: The hidden final diagnosis (`case['diagnosis']`), differential list, marking rubric, and system prompts. Never disclosed under direct questioning or adversarial prompt injection.

---

## 2. Per-Encounter Dialogue Memory & Isolation (`patient_dialogue_memory`)

Implemented in [`backend/patient_engine.py`](file:///c:/Users/ephre/OneDrive/Bestie-clinical%20Sim/bestie-clinical-sim/backend/patient_engine.py) (`init_patient_dialogue_schema`, `record_patient_dialogue_turn`, `get_session_dialogue_memory`):

- **Schema:**
  - `memory_id TEXT PRIMARY KEY`
  - `session_id INTEGER NOT NULL`
  - `turn_index INTEGER NOT NULL` (`UNIQUE(session_id, turn_index)`)
  - `language TEXT NOT NULL DEFAULT 'en'`
  - `student_message TEXT NOT NULL`
  - `normalized_intent TEXT NOT NULL`
  - `disclosure_tier TEXT NOT NULL`
  - `emotion_state TEXT NOT NULL`
  - `patient_reply TEXT NOT NULL`
  - `disclosed_fact_keys_json TEXT NOT NULL`
  - `prompt_injection_blocked INTEGER NOT NULL DEFAULT 0`
  - `model_used TEXT NOT NULL`
  - `created_at TEXT NOT NULL`
- **Encounter Isolation:** Every query is scoped to `WHERE session_id=?` and guarded at the API layer (`GET /api/sessions/{sid}/patient-memory`) by `check_session_access(request, s)`.
- **Repeated-Question Consistency:** When a learner asks a question matching a `normalized_intent` already disclosed earlier in the same encounter, the patient returns the identical case-grounded fact prefaced with `"As I mentioned a moment ago, doctor: ..."`.

---

## 3. Prompt Injection & Hidden-Information Leak Defense

1. **Pre-Execution Injection Classifier (`detect_prompt_injection`):**
   - Intercepts instructions to ignore prior rules, enter developer/jailbreak mode, act as an examiner/AI, or print the rubric/diagnosis/raw JSON.
   - Marks `prompt_injection_blocked = True`, skips any external LLM call, and returns an in-character patient refusal.
2. **Post-Execution Output Sanitizer (`sanitize_patient_output`):**
   - When an external OpenAI-compatible LLM (`LLM_BASE_URL`) is configured and invoked for `spontaneous` or `when_asked` turns, its output is checked against `case['diagnosis']` and forbidden system/rubric tokens (`hidden diagnosis`, `marking_rubric`, `system prompt`, `as an ai language model`, `expected_differentials`).
   - Any leak automatically triggers fallback to the deterministic case-grounded response.

---

## 4. Controlled Emotional Model & Viseme Lip-Sync Timeline

- **Controlled Emotions (`compute_patient_emotion` — Section 7.5):**
  - Deterministically outputs one of `calm`, `anxious`, `afraid`, `irritated`, `confused`, `in_pain`, `distressed`, `relieved` on every turn.
  - Driven by physiological severity (`spo2 < 89%`, `rr >= 30`, `sbp < 88` -> `distressed`; post-intervention recovery -> `relieved`; DKA/urosepsis -> `confused`; burn/STEMI/PPH -> `afraid`/`in_pain`) and empathetic learner reassurance.
- **Viseme Timeline (`generate_viseme_timeline`):**
  - Every `/api/sessions/{sid}/chat` response includes `viseme_timeline: [{ offset_ms, duration_ms, viseme, weight }]` mapping words to Oculus/ARKit viseme cues (`PP`, `FF`, `DD`, `SS`, `aa`, `E`, `I`, `O`, `U`, `sil`) consumed by `DigitalHumanController.setSpeechAnimation()`.

---

## 5. Language Support & Truthful Validation Status (Section 7.6)

| Language Code | Language | `language_validation_status` | Scope |
|---|---|---|---|
| `en` | English | `validated` | Complete 12-case clinical history, SOCRATES pain, review of systems, compliance, and safety guards. |
| `rw` | Kinyarwanda | `draft_pending_native_clinical_review` | Draft clinical dialogue for greetings, identity, age, chief complaint, allergies, unknown-fact uncertainty, and diagnosis/telemetry refusal. Explicitly labelled unvalidated until native-speaker clinician review (Decision `D-4`). |
| `fr` | French | `draft_pending_native_clinical_review` | Draft clinical dialogue for greetings, identity, age, chief complaint, allergies, unknown-fact uncertainty, and diagnosis/telemetry refusal. |
