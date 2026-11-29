"""FastAPI routes for the Bestie Voice Intelligence Engine (BVIE).

Security & privacy guarantees:
- All synthesis, transcription, correction, and realtime routes require authenticated sessions.
- Session-bound routes verify strict session ownership and `institution_id` isolation.
- Provider API keys stay exclusively on the backend; never returned in API responses or logs.
- Raw audio bytes are processed strictly in memory and never persisted to disk by default.
"""
from __future__ import annotations

import base64
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from voice.config import get_voice_settings
from voice.correction import correct_clinical_transcript
from voice.profiles import VOICE_PROFILES, resolve_voice_profile
from voice.providers import (
    VoiceProviderError,
    VoiceProviderUnavailableError,
    get_voice_service,
)

router = APIRouter(prefix="/api/voice", tags=["voice"])


def _require_voice_auth(request: Request) -> dict[str, Any]:
    """Authenticate caller using the platform's existing identity & session boundary."""
    import main as app_main

    return app_main.check_access(request)


def _check_optional_session_scope(request: Request, session_id: int | None) -> None:
    if session_id is None:
        return
    import main as app_main

    c = app_main.conn()
    try:
        s = c.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
        if not s:
            raise HTTPException(status_code=404, detail="Session not found.")
        app_main.check_session_access(request, s, clinical_write=False)
    finally:
        c.close()


class SynthesizeSpeechRequest(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    profile_id: str | None = Field(default=None, max_length=64)
    case_id: str | None = Field(default=None, max_length=80)
    phenotype: str | None = Field(default=None, max_length=64)
    role: str | None = Field(default=None, max_length=64)
    emotion: str | None = Field(default="calm", max_length=40)
    speed: float | None = Field(default=None, ge=0.75, le=1.25)
    quality: str | None = Field(default=None, max_length=16)
    provider: str | None = Field(default=None, max_length=32)
    response_format: str = Field(default="binary", max_length=16)  # binary | json
    include_alignment: bool = False
    session_id: int | None = None


class DictationChunkPayload(BaseModel):
    audio_base64: str = Field(min_length=4)
    content_type: str = Field(default="audio/webm", max_length=80)


class LongFormDictationRequest(BaseModel):
    chunks: list[DictationChunkPayload] = Field(min_length=1, max_length=24)
    language: str = Field(default="en", max_length=12)
    clinical_context: str = Field(default="patient_question", max_length=64)
    provider: str | None = Field(default=None, max_length=32)
    session_id: int | None = None


@router.get("/capabilities")
def voice_capabilities(request: Request) -> dict[str, Any]:
    _require_voice_auth(request)
    settings = get_voice_settings()
    return {
        "engine": "Bestie Voice Intelligence Engine (BVIE)",
        "version": "1.0.0",
        **settings.public_summary(),
        "profiles": [p.to_public_dict() for p in VOICE_PROFILES.values()],
    }


@router.get("/profiles")
def voice_profiles(request: Request) -> dict[str, Any]:
    _require_voice_auth(request)
    return {
        "profiles": [
            {
                "profile_id": p.profile_id,
                "display_name": p.display_name,
                "character_group": p.character_group,
                "gender_hint": p.gender_hint,
                "tone_description": p.tone_description,
                "default_speed": p.default_speed,
                "browser_fallback_pitch": p.browser_fallback_pitch,
                "browser_fallback_rate": p.browser_fallback_rate,
            }
            for p in VOICE_PROFILES.values()
        ]
    }


@router.post("/synthesize")
@router.post("/tts")
async def synthesize_speech(body: SynthesizeSpeechRequest, request: Request):
    _require_voice_auth(request)
    _check_optional_session_scope(request, body.session_id)

    service = get_voice_service()
    profile = resolve_voice_profile(
        profile_id=body.profile_id,
        case_id=body.case_id,
        phenotype=body.phenotype,
        role=body.role,
    )
    try:
        result = await service.synthesize(
            text=body.text,
            profile_id=profile.profile_id,
            case_id=body.case_id,
            phenotype=body.phenotype,
            role=body.role,
            emotion=body.emotion,
            speed=body.speed,
            quality=body.quality,
            provider=body.provider,
            include_alignment=body.include_alignment,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except VoiceProviderUnavailableError as exc:
        raise HTTPException(
            status_code=503,
            detail={
                "message": str(exc),
                "fallback": "browser_tts",
                "profile": {
                    "profile_id": profile.profile_id,
                    "gender_hint": profile.gender_hint,
                    "browser_fallback_pitch": profile.browser_fallback_pitch,
                    "browser_fallback_rate": profile.browser_fallback_rate,
                },
            },
        ) from exc
    except VoiceProviderError as exc:
        raise HTTPException(
            status_code=502,
            detail={
                "message": "Neural voice synthesis temporarily unavailable. Falling back safely.",
                "fallback": "browser_tts",
            },
        ) from exc

    wants_json = (
        body.response_format.lower() == "json"
        or "application/json" in (request.headers.get("accept") or "").lower()
    )
    if wants_json:
        return {
            "audio_base64": base64.b64encode(result.audio_bytes).decode("ascii"),
            "mime_type": result.mime_type,
            "provider": result.provider,
            "model": result.model,
            "voice_id": result.voice_id,
            "profile_id": result.profile_id,
            "cached": result.cached,
            "latency_ms": result.latency_ms,
            "alignment": result.character_alignment,
        }

    return Response(
        content=result.audio_bytes,
        media_type=result.mime_type,
        headers={
            "Cache-Control": "no-store",
            "X-Voice-Provider": result.provider,
            "X-Voice-Profile": result.profile_id,
            "X-Voice-Cached": "1" if result.cached else "0",
        },
    )


@router.post("/dictation/transcribe")
async def transcribe_long_form_dictation(body: LongFormDictationRequest, request: Request) -> dict[str, Any]:
    """Transcribe single- or multi-chunk long-form clinical dictation.

    CRITICAL SAFETY INVARIANT:
    This endpoint ONLY returns transcribed text for student review/correction.
    It NEVER submits transcripts to `/chat`, clinical notes, SBAR, or exam endpoints.
    """
    _require_voice_auth(request)
    _check_optional_session_scope(request, body.session_id)

    settings = get_voice_settings()
    decoded_chunks: list[tuple[bytes, str]] = []
    total_bytes = 0
    for idx, ch in enumerate(body.chunks):
        try:
            raw = base64.b64decode(ch.audio_base64, validate=True)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid base64 encoding in audio chunk {idx + 1}.") from exc
        if not raw:
            continue
        total_bytes += len(raw)
        if total_bytes > settings.max_audio_bytes:
            raise HTTPException(status_code=413, detail="Dictation audio exceeds the maximum allowed upload size.")
        decoded_chunks.append((raw, ch.content_type))

    if not decoded_chunks:
        raise HTTPException(status_code=400, detail="Empty dictation audio.")

    # Neutral clinical domain vocabulary hint (never reveals hidden case diagnosis)
    neutral_prompt = (
        "Clinical medical terminology, vital signs, SpO2, mmHg, bpm, mg, mL/kg, "
        "ABCDE, SBAR, dyspnoea, tachypnoea, cyanosis, auscultation, differential diagnosis."
    )

    service = get_voice_service()
    try:
        result = await service.transcribe_chunks(
            chunks=decoded_chunks,
            language=body.language,
            provider=body.provider,
            clinical_prompt=neutral_prompt,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except VoiceProviderUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except VoiceProviderError as exc:
        raise HTTPException(
            status_code=502,
            detail="Speech transcription provider unavailable. Please retry or use text input.",
        ) from exc

    return {
        "raw_transcript": result.text,
        "provider": result.provider,
        "model": result.model,
        "language": result.language,
        "chunks_processed": result.chunks_processed,
        "latency_ms": result.latency_ms,
        "clinical_context": body.clinical_context,
        "approval_required": True,
        "audio_retained": False,
    }


class CorrectTranscriptRequest(BaseModel):
    raw_transcript: str = Field(min_length=1, max_length=12000)
    language: str = Field(default="en", max_length=12)
    clinical_context: str = Field(default="patient_question", max_length=64)
    mode: str = Field(default="practice", max_length=24)
    session_id: int | None = None


@router.post("/correct")
def correct_transcript_endpoint(body: CorrectTranscriptRequest, request: Request) -> dict[str, Any]:
    """Refine clinical dictation grammar/ASR spelling while enforcing strict semantic preservation.

    Never submits to clinical endpoints and never injects clinical advice or diagnoses.
    """
    _require_voice_auth(request)
    _check_optional_session_scope(request, body.session_id)
    try:
        return correct_clinical_transcript(
            raw_transcript=body.raw_transcript,
            language=body.language,
            clinical_context=body.clinical_context,
            mode=body.mode,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
