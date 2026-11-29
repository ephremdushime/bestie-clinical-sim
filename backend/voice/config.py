"""Secure backend-only configuration for the Bestie Voice Intelligence Engine (BVIE).

Design guarantees:
- Provider API keys stay exclusively on the backend and are NEVER returned to clients.
- Placeholder values (e.g. `replace_with...`) are treated as unconfigured (fail-closed).
- Default audio retention is strictly ephemeral in-memory only (no disk persistence).
- Backward compatible with legacy `STT_BASE_URL` / `STT_API_KEY` / `STT_MODEL` env vars.
"""
from __future__ import annotations

import os
from dataclasses import dataclass

_PLACEHOLDER_MARKERS = ("replace_with", "your_secret", "your_api_key", "your_model_name", "changeme")


def _clean_secret(raw: str | None) -> str:
    val = (raw or "").strip()
    if not val:
        return ""
    low = val.lower()
    if any(marker in low for marker in _PLACEHOLDER_MARKERS):
        return ""
    return val


def _clean_str(raw: str | None, default: str = "") -> str:
    val = (raw or "").strip()
    return val if val else default


def _clean_int(raw: str | None, default: int, *, low: int, high: int) -> int:
    try:
        parsed = int(str(raw or "").strip())
    except ValueError:
        return default
    return max(low, min(high, parsed))


def _clean_float(raw: str | None, default: float, *, low: float, high: float) -> float:
    try:
        parsed = float(str(raw or "").strip())
    except ValueError:
        return default
    return max(low, min(high, parsed))


@dataclass(frozen=True)
class VoiceSettings:
    tts_provider_preference: str  # auto | openai | elevenlabs
    stt_provider_preference: str  # auto | openai | elevenlabs
    tts_quality: str  # standard | hd
    default_speed: float

    # OpenAI (preferred default when configured)
    openai_api_key: str
    openai_base_url: str
    openai_tts_model: str
    openai_tts_model_hd: str
    openai_stt_model: str
    openai_realtime_model: str

    # ElevenLabs
    elevenlabs_api_key: str
    elevenlabs_base_url: str
    elevenlabs_tts_model: str
    elevenlabs_stt_model: str

    # Legacy OpenAI-compatible STT fallback vars
    legacy_stt_base_url: str
    legacy_stt_api_key: str
    legacy_stt_model: str

    # Operational limits & privacy controls
    max_audio_bytes: int
    max_chunk_count: int
    max_transcript_chars: int
    stt_timeout_seconds: float
    tts_timeout_seconds: float
    realtime_enabled: bool
    audio_retention_policy: str

    @property
    def openai_configured(self) -> bool:
        return bool(self.openai_api_key)

    @property
    def elevenlabs_configured(self) -> bool:
        return bool(self.elevenlabs_api_key)

    @property
    def legacy_stt_configured(self) -> bool:
        return bool(self.legacy_stt_base_url and self.legacy_stt_api_key and self.legacy_stt_model)

    def available_tts_providers(self) -> list[str]:
        providers: list[str] = []
        if self.openai_configured:
            providers.append("openai")
        if self.elevenlabs_configured:
            providers.append("elevenlabs")
        return providers

    def available_stt_providers(self) -> list[str]:
        providers: list[str] = []
        if self.openai_configured or self.legacy_stt_configured:
            providers.append("openai")
        if self.elevenlabs_configured:
            providers.append("elevenlabs")
        return providers

    def public_summary(self) -> dict[str, object]:
        """Safe capability payload for clients — strictly excludes keys, secrets, and upstream URLs."""
        return {
            "tts_provider_preference": self.tts_provider_preference,
            "stt_provider_preference": self.stt_provider_preference,
            "available_tts_providers": self.available_tts_providers(),
            "available_stt_providers": self.available_stt_providers(),
            "neural_tts_ready": bool(self.available_tts_providers()),
            "stt_ready": bool(self.available_stt_providers()),
            "realtime_webrtc_ready": bool(self.realtime_enabled and self.openai_configured),
            "realtime_turn_stream_ready": True,
            "tts_quality": self.tts_quality,
            "default_speed": self.default_speed,
            "max_audio_bytes": self.max_audio_bytes,
            "max_chunk_count": self.max_chunk_count,
            "max_transcript_chars": self.max_transcript_chars,
            "audio_retention_policy": self.audio_retention_policy,
            "supported_languages": {
                "en": "primary",
                "rw": "pathway_draft_pending_native_review",
                "fr": "pathway_draft_pending_native_review",
            },
        }


def get_voice_settings() -> VoiceSettings:
    tts_pref = _clean_str(os.getenv("VOICE_TTS_PROVIDER"), "auto").lower()
    if tts_pref not in ("auto", "openai", "elevenlabs"):
        tts_pref = "auto"

    stt_pref = _clean_str(os.getenv("VOICE_STT_PROVIDER"), "auto").lower()
    if stt_pref not in ("auto", "openai", "elevenlabs"):
        stt_pref = "auto"

    quality = _clean_str(os.getenv("VOICE_TTS_QUALITY"), "standard").lower()
    if quality not in ("standard", "hd"):
        quality = "standard"

    openai_key = _clean_secret(os.getenv("OPENAI_API_KEY")) or _clean_secret(os.getenv("VOICE_OPENAI_API_KEY"))
    eleven_key = _clean_secret(os.getenv("ELEVENLABS_API_KEY")) or _clean_secret(os.getenv("VOICE_ELEVENLABS_API_KEY"))

    legacy_base = _clean_str(os.getenv("STT_BASE_URL")).rstrip("/")
    legacy_key = _clean_secret(os.getenv("STT_API_KEY"))
    legacy_model = _clean_secret(os.getenv("STT_MODEL"))

    realtime_flag = _clean_str(os.getenv("VOICE_REALTIME_ENABLED"), "true").lower() in ("1", "true", "yes", "on")

    return VoiceSettings(
        tts_provider_preference=tts_pref,
        stt_provider_preference=stt_pref,
        tts_quality=quality,
        default_speed=_clean_float(os.getenv("VOICE_TTS_SPEED"), 0.96, low=0.75, high=1.25),
        openai_api_key=openai_key,
        openai_base_url=_clean_str(os.getenv("OPENAI_BASE_URL"), "https://api.openai.com/v1").rstrip("/"),
        openai_tts_model=_clean_str(os.getenv("OPENAI_TTS_MODEL"), "gpt-4o-mini-tts"),
        openai_tts_model_hd=_clean_str(os.getenv("OPENAI_TTS_MODEL_HD"), "tts-1-hd"),
        openai_stt_model=_clean_str(os.getenv("OPENAI_STT_MODEL"), "gpt-4o-mini-transcribe"),
        openai_realtime_model=_clean_str(os.getenv("OPENAI_REALTIME_MODEL"), "gpt-4o-realtime-preview"),
        elevenlabs_api_key=eleven_key,
        elevenlabs_base_url=_clean_str(os.getenv("ELEVENLABS_BASE_URL"), "https://api.elevenlabs.io/v1").rstrip("/"),
        elevenlabs_tts_model=_clean_str(os.getenv("ELEVENLABS_TTS_MODEL"), "eleven_multilingual_v2"),
        elevenlabs_stt_model=_clean_str(os.getenv("ELEVENLABS_STT_MODEL"), "scribe_v1"),
        legacy_stt_base_url=legacy_base,
        legacy_stt_api_key=legacy_key,
        legacy_stt_model=legacy_model,
        max_audio_bytes=_clean_int(os.getenv("VOICE_MAX_AUDIO_BYTES"), 25 * 1024 * 1024, low=1024 * 1024, high=50 * 1024 * 1024),
        max_chunk_count=_clean_int(os.getenv("VOICE_MAX_CHUNK_COUNT"), 24, low=1, high=60),
        max_transcript_chars=_clean_int(os.getenv("VOICE_MAX_TRANSCRIPT_CHARS"), 12000, low=1000, high=40000),
        stt_timeout_seconds=_clean_float(os.getenv("VOICE_STT_TIMEOUT_SECONDS"), 45.0, low=5.0, high=120.0),
        tts_timeout_seconds=_clean_float(os.getenv("VOICE_TTS_TIMEOUT_SECONDS"), 30.0, low=5.0, high=90.0),
        realtime_enabled=realtime_flag,
        audio_retention_policy="ephemeral_memory_only_no_permanent_storage",
    )
