"""Bestie Voice Intelligence Engine (BVIE) — Shared Neural Speech & Dictation Subsystem.

Modular, provider-independent backend services:
  - config:     Secure backend-only provider & retention configuration
  - profiles:   Consistent clinical character voice profiles (patients & staff)
  - providers:  OpenAI and ElevenLabs TTS/STT adapters + bounded in-memory audio cache
  - correction: Clinical transcription correction with safety invariants (WP3)
  - realtime:   Low-latency conversational voice session & WebRTC broker (WP4)
  - viseme_aligner: Audio-synchronized phoneme-to-viseme alignment (WP5)
"""
from .config import VoiceSettings, get_voice_settings
from .profiles import VOICE_PROFILES, resolve_voice_profile
from .providers import VoiceService, get_voice_service

__all__ = [
    "VOICE_PROFILES",
    "VoiceService",
    "VoiceSettings",
    "get_voice_service",
    "get_voice_settings",
    "resolve_voice_profile",
]
