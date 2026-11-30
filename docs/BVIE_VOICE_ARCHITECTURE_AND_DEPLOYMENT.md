# Bestie Voice Intelligence Engine (BVIE) — Architecture, Benchmarking & Deployment Guide

> **Classification:** Automated engineering & integration tests PASS on branch `feat/voice-intelligence-engine`.  
> **Important Validation Boundary:** Live neural voice listening evaluations (OpenAI vs ElevenLabs recordings), physical Meta Quest 2/3 microphone/headset testing, real Android handset audio testing, and native Kinyarwanda (`rw`) / French (`fr`) clinical speech reviews have **NOT** yet been completed because no live provider API keys or physical headsets were attached during automated CI verification.

---

## 1. Architecture Overview (5 Provider-Independent Services)

BVIE upgrades speech input, clinical dictation, conversational audio, neural voice synthesis, and digital-human lip synchronization while keeping `backend/patient_engine.py`, `backend/simulation.py`, `backend/clinical_rules.py`, and `backend/osce_engine.py` as the sole deterministic authorities for clinical truth.

| Subsystem | Module(s) | Responsibility |
| :--- | :--- | :--- |
| **1. Neural TTS Service** | `backend/voice/providers.py`, `backend/voice/profiles.py`, `src/services/voiceService.js` | Provider-independent OpenAI & ElevenLabs adapters, 9 consistent character profiles (male/female/older/pediatric patients + nurse/consultant/resident/pharmacist), bounded in-memory LRU audio cache (64 items / 24 MB / 30 min TTL, zero disk persistence), automatic provider failover, graceful browser fallback when unconfigured. |
| **2. Long-Form STT Dictation** | `backend/voice/providers.py`, `backend/voice_routes.py`, `src/services/dictationController.js`, `src/components/voice/ClinicalDictationControl.jsx` | Multi-chunk audio dictation (up to 25 MB / 24 chunks / 12,000 chars / 5 min recording) across React Web (`EncounterView`) and VR/Quest (`VRApp`), configurable language (`en` primary, `rw`/`fr` draft pathway), live mic level meter, cancellation, retry, and **zero auto-submission**. |
| **3. Clinical Transcription Correction** | `backend/voice/correction.py`, `POST /api/voice/correct` | Repairs clinical ASR errors and punctuation while enforcing hard semantic safety invariants: **preserves all negations**, **never silently normalizes doses/units**, flags medications/doses/negations for confirmation, generates zero clinical advice, and runs strictly deterministic cleanup in `exam` mode. |
| **4. Real-Time Voice Conversation** | `backend/voice/realtime.py`, `src/services/realtimeVoiceClient.js` | Brokers short-lived OpenAI Realtime WebRTC ephemeral sessions (with hidden diagnosis & rubric stripped from instructions) OR runs authoritative backend turn-streaming (`POST /api/voice/realtime/turn`) with barge-in interruption (`POST /api/voice/realtime/interrupt`), live captions, and instant text fallback. |
| **5. Audio-to-Viseme Lip Sync** | `backend/voice/viseme_aligner.py`, `src/vr/digitalHuman/LipSyncTimelinePlayer.js`, `src/vr/digitalHuman/DigitalHumanController.js` | Replaces the legacy first-letter heuristic with provider audio timestamps (`provider_timestamps`) or multi-phoneme G2P alignment dynamically time-warped to decoded audio duration + live Web Audio RMS amplitude (`g2p_audio_envelope_sync`), driving both GLB morph targets (`viseme_*`, `jawOpen`) and procedural jaw fallback with clean reset on interruption. |

---

## 2. API Endpoints & Security Boundaries

All BVIE routes require valid authenticated bearer sessions (`401` if unauthenticated). Any route accepting `session_id` enforces exact session ownership and `institution_id` tenant isolation (`403`/`404` on cross-tenant access).

| Endpoint | Method | Purpose | Retention / Privacy |
| :--- | :--- | :--- | :--- |
| `/api/voice/capabilities` | `GET` | Configured providers, character profiles, limits, retention policy | Never returns API keys, secrets, or upstream URLs |
| `/api/voice/profiles` | `GET` | Character voice profile metadata | Static metadata only |
| `/api/voice/synthesize` (`/tts`) | `POST` | Server-side neural TTS (+ optional `viseme_timeline` & `alignment`) | Ephemeral in-memory LRU cache only; no disk writes |
| `/api/voice/transcribe` | `POST` | Single-blob STT (backward compatible with legacy VR endpoint; 25 MB / 12,000 chars / `?language=`) | Raw audio discarded immediately after request |
| `/api/voice/dictation/transcribe` | `POST` | Long-form multi-chunk dictation STT (`approval_required: true`) | Never persists audio; never auto-submits to clinical APIs |
| `/api/voice/correct` | `POST` | Clinical ASR cleanup + safety flags (`EDIT/APPROVE/RETRY/DISCARD`) | Stateless; exam-safe deterministic rules |
| `/api/voice/realtime/session` | `POST` | Ephemeral OpenAI Realtime WebRTC token OR turn-streaming fallback | Hidden diagnosis excluded from realtime prompt |
| `/api/voice/realtime/turn` | `POST` | Authoritative spoken turn (`STT → patient_engine → neural TTS`) | Logged to encounter ledger identically to `/chat` |
| `/api/voice/realtime/interrupt` | `POST` | Student barge-in interruption acknowledgment | Stateless |

---

## 3. Deployment Configuration (Backend `.env` Only)

Add provider keys **exclusively on the backend** (never in `VITE_*` variables, React code, or Git):

```env
# Preferred default provider: OpenAI (fallback automatically tries ElevenLabs if both are configured)
VOICE_TTS_PROVIDER=auto
VOICE_STT_PROVIDER=auto
VOICE_TTS_QUALITY=standard
VOICE_TTS_SPEED=0.96

# Option A — OpenAI (preferred unified STT + Neural TTS + Realtime WebRTC)
OPENAI_API_KEY=sk-...
OPENAI_TTS_MODEL=gpt-4o-mini-tts
OPENAI_STT_MODEL=gpt-4o-mini-transcribe
OPENAI_REALTIME_MODEL=gpt-4o-realtime-preview
VOICE_REALTIME_ENABLED=true

# Option B — ElevenLabs (natural studio voices + character-level lip-sync timestamps)
ELEVENLABS_API_KEY=...
ELEVENLABS_TTS_MODEL=eleven_multilingual_v2
ELEVENLABS_STT_MODEL=scribe_v1
```

---

## 4. Running the OpenAI vs ElevenLabs Voice Acceptance Benchmark

Once one or both provider API keys are added to your local `.env`, execute the repeatable benchmark harness to generate real audio recordings across all 8 standardized clinical scenarios (female patient, male respiratory patient, consultant, nurse, pediatric caregiver, medical terminology, drug names/doses/vitals, and cross-turn consistency):

```bash
# Offline structural check (no keys required):
python scripts/benchmark_voice_providers.py --dry-run --output-dir ./voice_benchmark_out

# Live side-by-side recording benchmark (requires OPENAI_API_KEY and/or ELEVENLABS_API_KEY in .env):
python scripts/benchmark_voice_providers.py --output-dir ./voice_benchmark_out
```

Listen to the saved `.mp3` files in `./voice_benchmark_out` and review `voice_benchmark_report.json` (`latency_ms`, `audio_bytes`, `has_character_alignment`) with clinical educators before locking `VOICE_TTS_PROVIDER` in staging/production.

---

## 5. Known Limitations & Pre-Production Release Checklist

- [ ] **Live Provider Listening Benchmark (NOT RUN — Pending API Keys):** Run `scripts/benchmark_voice_providers.py` with real OpenAI and ElevenLabs keys and record educator audio-quality ratings.
- [ ] **Physical Device Validation (NOT RUN — Pending Hardware):** Validate microphone capture, barge-in interruption, and neural audio playback on physical Android handsets, desktop browsers (Chrome/Edge/Safari), and Meta Quest 2/3 headsets.
- [ ] **Native Multilingual Clinical Speech Review (BLOCKED):** Kinyarwanda (`rw`) and French (`fr`) dictation/dialogue pathways remain `draft_pending_native_clinical_review`.
- [ ] **Rigged GLB Avatar Visual Lip-Sync Check (PENDING ASSET):** `DigitalHumanController` supports both GLB/GLTF morph targets (`viseme_*`, `jawOpen`) and the procedural anatomical rig fallback; visual lip-sync fidelity on photorealistic rigged GLB characters must be inspected once licensed clinical GLB assets are attached.
- [ ] **External Release Gates 1–4 (`docs/PRODUCTION_RELEASE_GATE.md`):** Automated voice tests do **not** replace clinical faculty sign-off, institutional/IRB approval, external staging rehearsal, or independent penetration testing.
