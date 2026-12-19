# Voice & AI Safety, Grounding, and Data-Privacy Policy (WP-11)

**Protocol Reference:** Bestie Clinical Sim — Engineering Remediation Protocol (WP-11 · Issue `#60`)  
**Policy Version:** `wp11-1.0`  
**External Provider Governance Status:** Technical safeguards implemented; formal institutional Data Processing Agreement (DPA) & provider retention-term sign-off required prior to student pilot.

---

## 1. Inventory of External AI & Voice Integrations

| Integration | Code Path | Environment Configuration | Data Transmitted Outbound | Server-Side Retention | Failure Fallback |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Optional Patient / Agent LLM** | `backend/main.py` (`llm_patient`), `backend/agents.py` (`orchestrate_agent_turn`) | `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL` | Fictional case facts, authoritative simulated vitals, and sanitized learner dialogue text (zero real patient PHI). | Text turns logged in simulation `encounter_events` / `patient_dialogue_memory`; zero external credentials exposed to clients. | Deterministic `patient_engine` / `_deterministic_agent_reply` with explicit `ai_service_status: "provider_unavailable_fallback"`. |
| **Speech-to-Text (STT)** | `backend/main.py` (`/api/voice/transcribe`), `backend/voice_routes.py` (`/api/voice/dictation/transcribe`, `/api/voice/realtime/turn`), `backend/voice/providers.py` | `OPENAI_API_KEY`, `ELEVENLABS_API_KEY`, or legacy `STT_BASE_URL`/`STT_API_KEY`/`STT_MODEL` | Ephemeral learner audio buffer + neutral medical vocabulary hint (never hidden diagnosis). | **Zero permanent audio retention (`audio_retained: false`).** Processed strictly in volatile memory and discarded immediately after transcription. | HTTP `503` (unconfigured) or `502` (provider outage) with explicit text-input fallback prompt; dictation always requires explicit learner approval before submission. |
| **Neural Text-to-Speech (TTS)** | `backend/voice_routes.py` (`/api/voice/synthesize`, `/api/voice/tts`), `backend/voice/providers.py` | `OPENAI_API_KEY`, `ELEVENLABS_API_KEY` | Fictional patient/staff reply text only. | Bounded in-memory LRU/TTL cache (`BoundedAudioCache`, zero disk writes). | HTTP `503`/`502` with `fallback: "browser_tts"` so browser SpeechSynthesis + on-screen captions take over seamlessly. |
| **Realtime WebRTC Voice** | `backend/voice_routes.py` (`/api/voice/realtime/session`), `backend/voice/realtime.py` | `OPENAI_API_KEY`, `VOICE_REALTIME_ENABLED=true` | Confidentialized fictional patient prompt (hidden diagnosis, rubric, and unperformed investigations stripped) + ephemeral audio stream. | Ephemeral WebRTC token only; zero server-side audio recordings. | Automatic downgrade to authoritative backend turn-streaming (`/api/voice/realtime/turn`) + text fallback. |

---

## 2. Non-Negotiable AI Clinical Safety Boundaries

1. **AI Cannot Directly Mutate Physiological Values:**
   - All physiological state (`vitals`, `status`, `clock`, `adverse_events`) is computed exclusively by deterministic replay in `backend/simulation.py` over the append-only `encounter_events` ledger.
   - Generated LLM dialogue text is strictly passive prose; it is never parsed into clinical actions, vital sign updates, or ledger mutations.
2. **AI Cannot Independently Authorize, Dispense, or Administer Medications:**
   - `ai_pharmacist` and all other AI agents are strictly prohibited from executing `dispense_medication`, `prescribe_medication`, `administer_medication`, or pharmacological interventions (`antibiotics`, `insulin`, `labetalol`, `magnesium_sulfate`, `oxytocin`, etc.).
   - Medication orders MUST pass through authenticated human clinical roles + `backend/medication_safety.py` + pharmacy/eMAR routes.
   - Permitted human-instructed bedside nursing tools on `ai_nurse` (`start_oxygen`, `start_fluids`, `apply_monitoring`, `measure_vitals`) must pass `clinical_rules.validate_intervention` and cannot bypass contraindications or prerequisites.
3. **Response Grounding & Leakage Guards:**
   - Every external LLM reply is checked by `backend/ai_voice_safety.py::validate_ai_response_grounding` (plus `patient_engine.sanitize_patient_output` for patient dialogue).
   - Responses leaking hidden diagnosis tokens, claiming autonomous medication authorization, or contradicting authoritative `SpO2` vitals are discarded and replaced with deterministic case-grounded replies.
4. **Prohibition on Real Patient Data (PHI):**
   - `scan_for_prohibited_real_patient_phi()` screens outbound prompts/messages for high-confidence real-patient identifiers before external provider transmission.
   - All cases are 100% fictional educational scenarios. No real patient records or PHI may ever be entered into the platform.
5. **Timeouts, Retries & Explicit Unavailability Notification:**
   - External LLM calls use bounded timeouts (`12s`) and a single retry on transient network/timeout/5xx errors (`post_json_with_retry`).
   - Provider outages never crash or corrupt the clinical encounter; responses carry explicit `ai_service_status` and `ai_unavailable_notice` metadata, and voice endpoints return explicit `503`/`502` fallback directives.

---

## 3. Institutional Privacy Review Gate (Required Before Student Pilot)

Before enabling any third-party AI or voice provider (`OpenAI`, `ElevenLabs`, or custom LLM/STT endpoint) in a supervised student pilot:
- [ ] Confirm zero-data-retention / non-training API terms with the selected external provider(s).
- [ ] Execute an institutional Data Processing Agreement (DPA) covering learner speech and text transcripts.
- [ ] Present the approved student privacy notice and consent form prior to first voice/AI use.
- [ ] Verify production deployment disables third-party external voice/LLM keys if institutional approval has not been granted (the platform operates 100% deterministically with text + browser fallback when keys are omitted).
