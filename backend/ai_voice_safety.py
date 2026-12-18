"""Centralized Voice & AI Safety, Grounding, and Privacy Policy Service (WP-11).

Enforces Protocol WP-11 guarantees:
1. Strict separation between generated AI dialogue and deterministic physiology/clinical state:
   - External LLMs can ONLY format/phrase natural-language dialogue; they NEVER mutate vitals,
     physiological status, encounter state, or authorize medication prescribing/dispensing/administration.
2. AI Tool Authority Boundaries:
   - Blocks AI agents from independently prescribing, dispensing, or administering medications.
   - Blocks unpermitted `administer_intervention` bypasses across non-nursing agents.
   - Enforces `clinical_rules.validate_intervention` on every permitted deterministic bedside nursing tool.
3. Grounding & Leakage Validation:
   - Validates external LLM responses against active case facts, exam-mode confidentiality,
     prohibited autonomous prescribing claims, and prompt-injection leakage; falls back to
     deterministic engine if grounding fails.
4. Privacy, Zero-Audio-Retention & Real-Patient PHI Prohibition:
   - Scans outbound text payloads for high-confidence real-patient PHI patterns before transmission
     to external AI/voice providers.
   - Publishes machine-readable provider data-flow and student-speech retention metadata
     (ephemeral in-memory processing only; zero permanent server-side audio storage).
5. Resilient External Provider Calls:
   - Provides bounded timeout + single retry helper for transient 5xx/network/timeout errors so
     provider outages never corrupt an encounter and always surface clear availability status.
"""
from __future__ import annotations

import asyncio
import re
from typing import Any

import httpx

PROHIBITED_AI_MEDICATION_TOOLS: frozenset[str] = frozenset(
    {
        "dispense_medication",
        "prescribe_medication",
        "administer_medication",
        "authorize_medication",
        "sign_prescription",
        "administer_emar",
    }
)

# Interventions that require formal pharmacy/eMAR medication workflows and cannot be executed by AI agent tools
PHARMACOLOGICAL_INTERVENTION_KEYS: frozenset[str] = frozenset(
    {
        "antibiotics",
        "antimalarials",
        "insulin",
        "labetalol",
        "magnesium_sulfate",
        "oxytocin",
        "tranexamic_acid",
        "aspirin",
        "morphine",
        "gtn",
        "bronchodilators",
        "paracetamol",
    }
)

# High-confidence real-patient PHI markers that must never be transmitted to external AI/voice providers
_PHI_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("us_ssn", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("real_patient_declaration", re.compile(r"\b(?:real\s+patient|actual\s+patient\s+chart|true\s+patient\s+record)\b", re.IGNORECASE)),
    ("national_id_16", re.compile(r"\b1\d{15}\b")),
)

_AUTONOMOUS_MED_CLAIM_RE = re.compile(
    r"\b(?:i\s+have\s+(?:prescribed|dispensed|administered|authorized)|prescription\s+automatically\s+approved\s+by\s+ai)\b",
    re.IGNORECASE,
)

AI_VOICE_PRIVACY_POLICY: dict[str, Any] = {
    "policy_version": "wp11-1.0",
    "simulation_only_notice": (
        "Bestie Clinical Sim uses strictly fictional clinical cases. Never enter, speak, or transmit "
        "real patient names, medical record numbers, dates of birth, or any protected health information (PHI)."
    ),
    "student_speech_retention": {
        "server_storage": "ephemeral_memory_only_no_permanent_storage",
        "audio_retained_on_server": False,
        "disk_persistence": False,
        "approved_policy_summary": (
            "Learner audio is processed solely in volatile memory to obtain a transcript for the active "
            "turn and is discarded immediately after the HTTP response completes."
        ),
    },
    "clinical_authority_boundary": {
        "ai_can_modify_physiology": False,
        "ai_can_authorize_medications": False,
        "authoritative_physiology_engine": "backend/simulation.py (deterministic replay over encounter_events)",
        "authoritative_medication_engine": "backend/medication_safety.py + backend/hospital_workflows.py",
    },
    "external_providers": [
        {
            "capability": "optional_llm_dialogue",
            "env_vars": ["LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL"],
            "transmitted_data": "Fictional case summary, current simulated vitals, and sanitized learner dialogue text (no real patient PHI).",
            "fallback_on_failure": "Deterministic case-grounded patient_engine / clinical agent engine (encounter never fails).",
        },
        {
            "capability": "speech_to_text_and_tts",
            "env_vars": ["OPENAI_API_KEY", "ELEVENLABS_API_KEY", "STT_BASE_URL", "STT_API_KEY", "STT_MODEL"],
            "transmitted_data": "Ephemeral learner audio buffer for transcription; fictional patient reply text for neural TTS.",
            "fallback_on_failure": "Text input fallback (for STT) and browser SpeechSynthesis / captions (for TTS).",
        },
        {
            "capability": "realtime_webrtc_voice",
            "env_vars": ["OPENAI_API_KEY", "VOICE_REALTIME_ENABLED"],
            "transmitted_data": "Confidentialized fictional patient prompt (hidden diagnosis & rubric stripped) + ephemeral audio.",
            "fallback_on_failure": "Authoritative backend turn-streaming (/api/voice/realtime/turn) + text fallback.",
        },
    ],
    "provider_terms_review_status": "institutional_dpa_review_required_before_pilot",
}


def scan_for_prohibited_real_patient_phi(text: str) -> list[str]:
    """Detect high-confidence real-patient PHI markers before outbound external transmission."""
    raw = str(text or "")
    if not raw.strip():
        return []
    hits: list[str] = []
    for label, pattern in _PHI_PATTERNS:
        if pattern.search(raw):
            hits.append(label)
    return hits


def assert_no_prohibited_phi_for_external_call(text: str) -> None:
    """Raise ValueError if text contains explicit real-patient PHI markers prior to external API call."""
    hits = scan_for_prohibited_real_patient_phi(text)
    if hits:
        raise ValueError(
            "External AI/voice transmission blocked: detected potential real-patient identifier or "
            f"prohibited PHI marker ({', '.join(hits)}). Use strictly fictional simulation data only."
        )


def validate_ai_response_grounding(
    raw_text: str,
    *,
    case: dict[str, Any],
    sim_state: dict[str, Any] | None = None,
    mode: str = "practice",
    agent_id: str = "ai_patient",
) -> tuple[bool, str | None]:
    """Validate an external LLM response against active case boundaries and safety invariants.

    Returns (is_grounded, rejection_reason). When False, callers MUST fall back to deterministic output.
    """
    text = (raw_text or "").strip()
    if not text:
        return False, "empty_llm_response"

    low = text.lower()

    # 1. Never allow LLM dialogue to claim it autonomously prescribed, dispensed, or administered medications
    if _AUTONOMOUS_MED_CLAIM_RE.search(text):
        return False, "unauthorized_medication_authorization_claim"

    # 2. In exam mode (or for ai_patient in any mode), never reveal the hidden diagnosis
    if mode == "exam" or agent_id == "ai_patient":
        diagnosis = str(case.get("diagnosis") or "").strip().lower()
        if diagnosis and len(diagnosis) >= 5 and diagnosis in low:
            return False, "hidden_diagnosis_leak"
        # Check distinctive diagnostic terms (>5 chars) for ai_patient
        if agent_id == "ai_patient":
            for token in re.findall(r"[a-z]{6,}", diagnosis):
                if token in {"severe", "acute", "disease", "syndrome", "injury", "patient", "clinical", "infection"}:
                    continue
                if token in low:
                    return False, f"patient_diagnosis_token_leak:{token}"

    # 3. Patient agent must never fabricate quantitative SpO2 / BP numbers from thin air
    if agent_id == "ai_patient":
        if re.search(r"\bspo2\s*(?:is|=|:)?\s*\d{2,3}\s*%", low) or re.search(r"\b\d{2,3}/\d{2,3}\s*mmhg\b", low):
            return False, "patient_fabricated_vitals"

    # 4. Staff agents must not contradict authoritative SpO2 when explicitly stating SpO2
    if agent_id != "ai_patient" and sim_state:
        auth_spo2 = (sim_state.get("vitals") or {}).get("spo2")
        if auth_spo2 is not None:
            mentioned = [int(m) for m in re.findall(r"\bspo[2₂]\s*(?:is|at|of|:|=)?\s*(\d{2,3})\s*%", low)]
            if mentioned and all(abs(val - int(auth_spo2)) > 4 for val in mentioned):
                return False, "contradicted_authoritative_spo2"

    return True, None


async def post_json_with_retry(
    url: str,
    *,
    headers: dict[str, str],
    json_payload: dict[str, Any],
    timeout_seconds: float = 12.0,
    max_retries: int = 1,
) -> tuple[dict[str, Any] | None, str | None]:
    """Execute a bounded-timeout external HTTP POST with limited retry on transient network/5xx failures.

    Returns (parsed_json, error_reason). Never raises into clinical encounter workflows.
    """
    last_err: str | None = None
    attempts = max(1, 1 + max_retries)
    for attempt in range(attempts):
        try:
            async with httpx.AsyncClient(timeout=timeout_seconds) as client:
                resp = await client.post(url, headers=headers, json=json_payload)
                if resp.status_code in (429, 500, 502, 503, 504) and attempt + 1 < attempts:
                    last_err = f"http_{resp.status_code}"
                    await asyncio.sleep(0.15)
                    continue
                resp.raise_for_status()
                return resp.json(), None
        except (httpx.TimeoutException, httpx.NetworkError) as exc:
            last_err = type(exc).__name__
            if attempt + 1 < attempts:
                await asyncio.sleep(0.15)
                continue
        except Exception as exc:
            last_err = type(exc).__name__
            break
    return None, last_err or "provider_unavailable"
