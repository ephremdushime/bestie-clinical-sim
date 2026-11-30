"""Bestie Voice Intelligence Engine (BVIE) — Real-Time Voice Conversation Service (WP4).

Supports two complementary real-time transports under one strict clinical-authority contract:
1. OpenAI Realtime WebRTC Ephemeral Session Broker (`POST /api/voice/realtime/session`)
   - Issues short-lived client secrets when `OPENAI_API_KEY` and `VOICE_REALTIME_ENABLED=true`.
   - Explicitly strips hidden diagnosis, rubric items, and unperformed investigations from the
     realtime system prompt so the voice model CANNOT leak exam answers or invent clinical findings.
2. Authoritative Turn-Based Voice Streaming (`POST /api/voice/realtime/turn`)
   - Routes every student spoken turn through the deterministic backend `patient_engine` +
     `encounter_events` ledger + neural TTS synthesis + viseme alignment.
   - Supports immediate student barge-in / interruption and seamless text fallback.
"""
from __future__ import annotations

import json
import secrets
from typing import Any

import httpx

from .config import VoiceSettings, get_voice_settings
from .profiles import resolve_voice_profile
from .providers import VoiceProviderError, VoiceProviderUnavailableError


def build_confidential_realtime_instructions(case: dict[str, Any], sim_state: dict[str, Any] | None = None) -> str:
    """Build case-grounded realtime audio instructions that NEVER expose hidden diagnosis or rubric."""
    safe_facts = {
        "age": case.get("age"),
        "sex": case.get("sex"),
        "appearance": case.get("appearance"),
        "opening": case.get("opening"),
        "facts": case.get("facts") or {},
        "allergies": case.get("allergies"),
        "current_status": (sim_state or {}).get("status", "baseline"),
    }
    return (
        "You are role-playing ONLY the fictional standardized patient in a medical education simulation. "
        "STRICT CLINICAL GOVERNANCE RULES:\n"
        "1. Answer ONLY what the patient personally experiences or knows from the fixed case facts below.\n"
        "2. NEVER name a medical diagnosis, NEVER coach or advise the student, and NEVER reveal exam answers.\n"
        "3. NEVER invent physical examination signs, vital sign numbers, laboratory results, or imaging findings; "
        "tell the student to examine you, check the bedside monitor, or order investigations.\n"
        "4. If asked an unknown fact, say you are unsure.\n"
        "5. Keep responses natural, concise (1-3 spoken sentences), and stop immediately if the clinician interrupts you.\n"
        f"FIXED PATIENT FACTS (DO NOT CONTRADICT): {json.dumps(safe_facts, ensure_ascii=False)}"
    )


async def broker_openai_realtime_session(
    *,
    case: dict[str, Any],
    sim_state: dict[str, Any] | None = None,
    session_id: int,
    language: str = "en",
    settings: VoiceSettings | None = None,
) -> dict[str, Any]:
    """Request an ephemeral OpenAI Realtime WebRTC client token, or cleanly report turn-streaming fallback."""
    cfg = settings or get_voice_settings()
    profile = resolve_voice_profile(case_id=str(case.get("id") or ""))
    instructions = build_confidential_realtime_instructions(case, sim_state)

    if not cfg.realtime_enabled or not cfg.openai_configured:
        return {
            "transport": "turn_streaming_fallback",
            "webrtc_available": False,
            "reason": "OpenAI Realtime WebRTC requires OPENAI_API_KEY and VOICE_REALTIME_ENABLED=true. Using authoritative backend turn-streaming voice mode.",
            "session_id": session_id,
            "voice_profile_id": profile.profile_id,
            "voice_id": profile.openai_voice,
            "language": language,
            "turn_endpoint": "/api/voice/realtime/turn",
            "interrupt_endpoint": "/api/voice/realtime/interrupt",
            "clinical_authority": "backend_patient_engine",
            "captions_enabled": True,
            "text_fallback_available": True,
        }

    url = f"{cfg.openai_base_url}/realtime/sessions"
    payload: dict[str, Any] = {
        "model": cfg.openai_realtime_model,
        "voice": profile.openai_voice,
        "modalities": ["audio", "text"],
        "instructions": instructions,
        "input_audio_transcription": {"model": cfg.openai_stt_model},
        "turn_detection": {
            "type": "server_vad",
            "threshold": 0.5,
            "prefix_padding_ms": 300,
            "silence_duration_ms": 550,
            "create_response": True,
            "interrupt_response": True,
        },
    }

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                url,
                headers={
                    "Authorization": f"Bearer {cfg.openai_api_key}",
                    "Content-Type": "application/json",
                },
                json=payload,
            )
            resp.raise_for_status()
            data = resp.json()
    except Exception as exc:
        raise VoiceProviderError(f"Realtime WebRTC broker failed: {type(exc).__name__}") from exc

    client_secret = data.get("client_secret") or {}
    ephemeral_value = client_secret.get("value") if isinstance(client_secret, dict) else str(client_secret or "")
    if not ephemeral_value:
        raise VoiceProviderError("Realtime broker did not return an ephemeral client secret.")

    return {
        "transport": "webrtc_openai",
        "webrtc_available": True,
        "session_id": session_id,
        "realtime_session_id": data.get("id") or f"rt-{secrets.token_hex(6)}",
        "ephemeral_token": ephemeral_value,
        "expires_at": client_secret.get("expires_at") if isinstance(client_secret, dict) else None,
        "model": data.get("model") or cfg.openai_realtime_model,
        "voice_profile_id": profile.profile_id,
        "voice_id": profile.openai_voice,
        "language": language,
        "turn_endpoint": "/api/voice/realtime/turn",
        "interrupt_endpoint": "/api/voice/realtime/interrupt",
        "clinical_authority": "backend_patient_engine_authoritative",
        "captions_enabled": True,
        "text_fallback_available": True,
    }
