"""Provider-independent neural TTS and STT adapters (OpenAI & ElevenLabs) + bounded audio cache.

Design guarantees:
- All provider API keys stay on the backend; never returned to clients or logged.
- Supports OpenAI (preferred default) and ElevenLabs via uniform interfaces.
- Automatic failover across configured neural providers; raises VoiceProviderUnavailableError
  when no neural provider is configured so callers can cleanly invoke browser/text fallback.
- Bounded in-memory TTS cache reduces repeated synthesis latency with zero disk persistence.
"""
from __future__ import annotations

import hashlib
import re
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from .config import VoiceSettings, get_voice_settings
from .profiles import EMOTION_SPEED_MODIFIER, VoiceProfile, resolve_voice_profile

_STAGE_DIRECTION_RE = re.compile(r"\*[^*]+\*")

SUPPORTED_AUDIO_EXTENSIONS: dict[str, str] = {
    "audio/webm": "webm",
    "video/webm": "webm",
    "audio/ogg": "ogg",
    "audio/mp4": "mp4",
    "audio/m4a": "m4a",
    "audio/x-m4a": "m4a",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "audio/mpeg": "mp3",
    "audio/mp3": "mp3",
    "audio/flac": "flac",
}


class VoiceProviderError(RuntimeError):
    """Base error for upstream speech provider failures."""


class VoiceProviderUnavailableError(VoiceProviderError):
    """Raised when no neural provider is configured or enabled."""


@dataclass
class SynthesisResult:
    audio_bytes: bytes
    mime_type: str
    provider: str
    model: str
    voice_id: str
    profile_id: str
    cached: bool = False
    latency_ms: float = 0.0
    character_alignment: list[dict[str, Any]] | None = None


@dataclass
class TranscriptionResult:
    text: str
    provider: str
    model: str
    language: str
    latency_ms: float = 0.0
    chunks_processed: int = 1


class TTSProvider(Protocol):
    name: str

    async def synthesize(
        self,
        *,
        text: str,
        profile: VoiceProfile,
        speed: float,
        quality: str,
        emotion: str | None = None,
        include_alignment: bool = False,
    ) -> SynthesisResult: ...


class STTProvider(Protocol):
    name: str

    async def transcribe(
        self,
        *,
        audio_bytes: bytes,
        content_type: str,
        language: str = "en",
        prompt: str | None = None,
    ) -> TranscriptionResult: ...


def sanitize_spoken_text(text: str) -> str:
    """Remove non-spoken markdown/stage directions while preserving clinical measurements."""
    cleaned = _STAGE_DIRECTION_RE.sub(" ", text or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned or (text or "").strip()


class BoundedAudioCache:
    """Thread-safe LRU + TTL in-memory cache for synthesized neural audio (no disk writes)."""

    def __init__(self, *, max_entries: int = 64, max_bytes: int = 24 * 1024 * 1024, ttl_seconds: float = 1800.0):
        self._lock = threading.Lock()
        self._entries: OrderedDict[str, tuple[float, SynthesisResult]] = OrderedDict()
        self._max_entries = max_entries
        self._max_bytes = max_bytes
        self._ttl_seconds = ttl_seconds
        self._current_bytes = 0

    def get(self, key: str) -> SynthesisResult | None:
        now = time.monotonic()
        with self._lock:
            item = self._entries.get(key)
            if not item:
                return None
            expires_at, result = item
            if now >= expires_at:
                self._entries.pop(key, None)
                self._current_bytes = max(0, self._current_bytes - len(result.audio_bytes))
                return None
            self._entries.move_to_end(key)
            return SynthesisResult(
                audio_bytes=result.audio_bytes,
                mime_type=result.mime_type,
                provider=result.provider,
                model=result.model,
                voice_id=result.voice_id,
                profile_id=result.profile_id,
                cached=True,
                latency_ms=0.0,
                character_alignment=result.character_alignment,
            )

    def put(self, key: str, result: SynthesisResult) -> None:
        size = len(result.audio_bytes)
        if size <= 0 or size > self._max_bytes // 2:
            return
        expires_at = time.monotonic() + self._ttl_seconds
        with self._lock:
            if key in self._entries:
                _, prev = self._entries.pop(key)
                self._current_bytes = max(0, self._current_bytes - len(prev.audio_bytes))
            while self._entries and (
                len(self._entries) >= self._max_entries or self._current_bytes + size > self._max_bytes
            ):
                _, evicted = self._entries.popitem(last=False)
                self._current_bytes = max(0, self._current_bytes - len(evicted.audio_bytes))
            self._entries[key] = (expires_at, result)
            self._current_bytes += size

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
            self._current_bytes = 0


class OpenAITTSProvider:
    name = "openai"

    def __init__(self, settings: VoiceSettings):
        self.settings = settings

    async def synthesize(
        self,
        *,
        text: str,
        profile: VoiceProfile,
        speed: float,
        quality: str,
        emotion: str | None = None,
        include_alignment: bool = False,
    ) -> SynthesisResult:
        if not self.settings.openai_configured:
            raise VoiceProviderUnavailableError("OpenAI TTS is not configured.")
        model = self.settings.openai_tts_model_hd if quality == "hd" else self.settings.openai_tts_model
        url = f"{self.settings.openai_base_url}/audio/speech"
        payload: dict[str, Any] = {
            "model": model,
            "voice": profile.openai_voice,
            "input": text,
            "response_format": "mp3",
            "speed": round(max(0.75, min(1.25, speed)), 2),
        }
        if "gpt-4o" in model:
            instructions = profile.openai_instructions
            if emotion and emotion != "calm":
                instructions = f"{instructions} Convey subtle {emotion.replace('_', ' ')} clinical affect without exaggerating."
            payload["instructions"] = instructions

        started = time.perf_counter()
        async with httpx.AsyncClient(timeout=self.settings.tts_timeout_seconds) as client:
            resp = await client.post(
                url,
                headers={
                    "Authorization": f"Bearer {self.settings.openai_api_key}",
                    "Content-Type": "application/json",
                },
                json=payload,
            )
            resp.raise_for_status()
            audio = resp.content
        if not audio:
            raise VoiceProviderError("OpenAI TTS returned empty audio.")
        elapsed = round((time.perf_counter() - started) * 1000.0, 2)
        return SynthesisResult(
            audio_bytes=audio,
            mime_type="audio/mpeg",
            provider=self.name,
            model=model,
            voice_id=profile.openai_voice,
            profile_id=profile.profile_id,
            cached=False,
            latency_ms=elapsed,
            character_alignment=None,
        )


class ElevenLabsTTSProvider:
    name = "elevenlabs"

    def __init__(self, settings: VoiceSettings):
        self.settings = settings

    async def synthesize(
        self,
        *,
        text: str,
        profile: VoiceProfile,
        speed: float,
        quality: str,
        emotion: str | None = None,
        include_alignment: bool = False,
    ) -> SynthesisResult:
        if not self.settings.elevenlabs_configured:
            raise VoiceProviderUnavailableError("ElevenLabs TTS is not configured.")
        voice_id = profile.elevenlabs_voice_id
        suffix = "/with-timestamps" if include_alignment else ""
        url = f"{self.settings.elevenlabs_base_url}/text-to-speech/{voice_id}{suffix}"
        payload: dict[str, Any] = {
            "text": text,
            "model_id": self.settings.elevenlabs_tts_model,
            "voice_settings": {
                "stability": profile.elevenlabs_stability,
                "similarity_boost": profile.elevenlabs_similarity_boost,
                "speed": round(max(0.75, min(1.25, speed)), 2),
            },
        }
        started = time.perf_counter()
        async with httpx.AsyncClient(timeout=self.settings.tts_timeout_seconds) as client:
            resp = await client.post(
                url,
                headers={
                    "xi-api-key": self.settings.elevenlabs_api_key,
                    "Accept": "application/json" if include_alignment else "audio/mpeg",
                    "Content-Type": "application/json",
                },
                json=payload,
            )
            resp.raise_for_status()

            alignment_rows: list[dict[str, Any]] | None = None
            if include_alignment:
                import base64

                data = resp.json()
                audio_b64 = str(data.get("audio_base64") or "")
                audio = base64.b64decode(audio_b64) if audio_b64 else b""
                raw_align = data.get("alignment") or data.get("normalized_alignment") or {}
                chars = raw_align.get("characters") or []
                starts = raw_align.get("character_start_times_seconds") or []
                ends = raw_align.get("character_end_times_seconds") or []
                if chars and len(chars) == len(starts) == len(ends):
                    alignment_rows = [
                        {
                            "char": str(ch),
                            "start_ms": int(round(float(st) * 1000.0)),
                            "end_ms": int(round(float(en) * 1000.0)),
                        }
                        for ch, st, en in zip(chars, starts, ends)
                    ]
            else:
                audio = resp.content
        if not audio:
            raise VoiceProviderError("ElevenLabs TTS returned empty audio.")
        elapsed = round((time.perf_counter() - started) * 1000.0, 2)
        return SynthesisResult(
            audio_bytes=audio,
            mime_type="audio/mpeg",
            provider=self.name,
            model=self.settings.elevenlabs_tts_model,
            voice_id=voice_id,
            profile_id=profile.profile_id,
            cached=False,
            latency_ms=elapsed,
            character_alignment=alignment_rows,
        )


class OpenAISTTProvider:
    name = "openai"

    def __init__(self, settings: VoiceSettings):
        self.settings = settings

    async def transcribe(
        self,
        *,
        audio_bytes: bytes,
        content_type: str,
        language: str = "en",
        prompt: str | None = None,
    ) -> TranscriptionResult:
        if self.settings.openai_configured:
            base = self.settings.openai_base_url
            api_key = self.settings.openai_api_key
            model = self.settings.openai_stt_model
        elif self.settings.legacy_stt_configured:
            base = self.settings.legacy_stt_base_url
            api_key = self.settings.legacy_stt_api_key
            model = self.settings.legacy_stt_model
        else:
            raise VoiceProviderUnavailableError("OpenAI / OpenAI-compatible STT is not configured.")

        url = base if base.endswith("/audio/transcriptions") else f"{base}/audio/transcriptions"
        ext = SUPPORTED_AUDIO_EXTENSIONS.get(content_type, "webm")
        form_data: dict[str, Any] = {"model": model}
        lang_clean = (language or "en").strip().lower()
        # OpenAI Whisper/GPT-4o transcribe accepts ISO-639-1 language hints when explicit
        if lang_clean and lang_clean != "auto" and len(lang_clean) == 2:
            form_data["language"] = lang_clean
        if prompt:
            form_data["prompt"] = prompt[:400]

        started = time.perf_counter()
        async with httpx.AsyncClient(timeout=self.settings.stt_timeout_seconds) as client:
            resp = await client.post(
                url,
                headers={"Authorization": f"Bearer {api_key}"},
                data=form_data,
                files={"file": (f"dictation.{ext}", audio_bytes, content_type)},
            )
            resp.raise_for_status()
            text = str(resp.json().get("text") or "").strip()[: self.settings.max_transcript_chars]
        elapsed = round((time.perf_counter() - started) * 1000.0, 2)
        return TranscriptionResult(
            text=text,
            provider=self.name,
            model=model,
            language=lang_clean or "en",
            latency_ms=elapsed,
            chunks_processed=1,
        )


class ElevenLabsSTTProvider:
    name = "elevenlabs"

    def __init__(self, settings: VoiceSettings):
        self.settings = settings

    async def transcribe(
        self,
        *,
        audio_bytes: bytes,
        content_type: str,
        language: str = "en",
        prompt: str | None = None,
    ) -> TranscriptionResult:
        if not self.settings.elevenlabs_configured:
            raise VoiceProviderUnavailableError("ElevenLabs STT is not configured.")
        url = f"{self.settings.elevenlabs_base_url}/speech-to-text"
        ext = SUPPORTED_AUDIO_EXTENSIONS.get(content_type, "webm")
        form_data: dict[str, Any] = {"model_id": self.settings.elevenlabs_stt_model}
        lang_clean = (language or "en").strip().lower()
        if lang_clean and lang_clean != "auto":
            form_data["language_code"] = lang_clean

        started = time.perf_counter()
        async with httpx.AsyncClient(timeout=self.settings.stt_timeout_seconds) as client:
            resp = await client.post(
                url,
                headers={"xi-api-key": self.settings.elevenlabs_api_key},
                data=form_data,
                files={"file": (f"dictation.{ext}", audio_bytes, content_type)},
            )
            resp.raise_for_status()
            text = str(resp.json().get("text") or "").strip()[: self.settings.max_transcript_chars]
        elapsed = round((time.perf_counter() - started) * 1000.0, 2)
        return TranscriptionResult(
            text=text,
            provider=self.name,
            model=self.settings.elevenlabs_stt_model,
            language=lang_clean or "en",
            latency_ms=elapsed,
            chunks_processed=1,
        )


class VoiceService:
    """Orchestrates provider selection, failover, character profiles, and bounded TTS caching."""

    def __init__(self, settings: VoiceSettings | None = None, cache: BoundedAudioCache | None = None):
        self._explicit_settings = settings
        self.cache = cache or BoundedAudioCache()

    @property
    def settings(self) -> VoiceSettings:
        return self._explicit_settings if self._explicit_settings is not None else get_voice_settings()

    def _ordered_tts_providers(self, requested: str | None = None) -> list[TTSProvider]:
        s = self.settings
        pref = (requested or s.tts_provider_preference or "auto").strip().lower()
        all_map: dict[str, TTSProvider] = {
            "openai": OpenAITTSProvider(s),
            "elevenlabs": ElevenLabsTTSProvider(s),
        }
        available = s.available_tts_providers()
        if not available:
            return []
        if pref in available:
            order = [pref] + [p for p in available if p != pref]
        else:
            # Auto prefers OpenAI first, then ElevenLabs
            order = [p for p in ("openai", "elevenlabs") if p in available]
        return [all_map[name] for name in order]

    def _ordered_stt_providers(self, requested: str | None = None) -> list[STTProvider]:
        s = self.settings
        pref = (requested or s.stt_provider_preference or "auto").strip().lower()
        all_map: dict[str, STTProvider] = {
            "openai": OpenAISTTProvider(s),
            "elevenlabs": ElevenLabsSTTProvider(s),
        }
        available = s.available_stt_providers()
        if not available:
            return []
        if pref in available:
            order = [pref] + [p for p in available if p != pref]
        else:
            order = [p for p in ("openai", "elevenlabs") if p in available]
        return [all_map[name] for name in order]

    async def synthesize(
        self,
        *,
        text: str,
        profile_id: str | None = None,
        case_id: str | None = None,
        phenotype: str | None = None,
        role: str | None = None,
        emotion: str | None = None,
        speed: float | None = None,
        quality: str | None = None,
        provider: str | None = None,
        include_alignment: bool = False,
    ) -> SynthesisResult:
        spoken = sanitize_spoken_text(text)
        if not spoken:
            raise ValueError("Spoken text must not be empty.")
        if len(spoken) > 4000:
            spoken = spoken[:4000]

        profile = resolve_voice_profile(
            profile_id=profile_id,
            case_id=case_id,
            phenotype=phenotype,
            role=role,
        )
        eff_quality = (quality or self.settings.tts_quality or "standard").strip().lower()
        if eff_quality not in ("standard", "hd"):
            eff_quality = "standard"

        base_speed = speed if speed is not None else profile.default_speed
        emotion_mult = EMOTION_SPEED_MODIFIER.get((emotion or "calm").strip().lower(), 1.0)
        eff_speed = round(max(0.75, min(1.25, float(base_speed) * emotion_mult)), 2)

        providers = self._ordered_tts_providers(provider)
        if not providers:
            raise VoiceProviderUnavailableError(
                "No neural TTS provider is configured on the server. Configure OPENAI_API_KEY or ELEVENLABS_API_KEY, or use browser fallback."
            )

        last_error: Exception | None = None
        for idx, prov in enumerate(providers):
            text_hash = hashlib.sha256(spoken.encode("utf-8")).hexdigest()
            cache_key = f"{prov.name}:{profile.profile_id}:{eff_quality}:{eff_speed}:{emotion or 'calm'}:{int(include_alignment)}:{text_hash}"
            cached = self.cache.get(cache_key)
            if cached is not None:
                return cached
            try:
                result = await prov.synthesize(
                    text=spoken,
                    profile=profile,
                    speed=eff_speed,
                    quality=eff_quality,
                    emotion=emotion,
                    include_alignment=include_alignment,
                )
                self.cache.put(cache_key, result)
                return result
            except Exception as exc:
                last_error = exc
                if idx + 1 < len(providers):
                    continue
        raise VoiceProviderError(f"All configured neural TTS providers failed: {type(last_error).__name__}")

    async def transcribe_chunks(
        self,
        *,
        chunks: list[tuple[bytes, str]],
        language: str = "en",
        provider: str | None = None,
        clinical_prompt: str | None = None,
    ) -> TranscriptionResult:
        if not chunks:
            raise ValueError("At least one audio chunk is required.")
        s = self.settings
        if len(chunks) > s.max_chunk_count:
            raise ValueError(f"Too many audio chunks (maximum {s.max_chunk_count}).")
        total_bytes = sum(len(b) for b, _ in chunks)
        if total_bytes <= 0:
            raise ValueError("Empty audio recording.")
        if total_bytes > s.max_audio_bytes:
            raise ValueError(f"Audio recording exceeds maximum size of {s.max_audio_bytes} bytes.")

        providers = self._ordered_stt_providers(provider)
        if not providers:
            raise VoiceProviderUnavailableError(
                "Speech transcription is not configured on the server. Configure OPENAI_API_KEY, ELEVENLABS_API_KEY, or STT_* variables, or use the text fallback."
            )

        started = time.perf_counter()
        parts: list[str] = []
        used_provider = ""
        used_model = ""
        for audio_bytes, content_type in chunks:
            if not audio_bytes:
                continue
            ctype = (content_type or "audio/webm").split(";")[0].strip().lower()
            if ctype not in SUPPORTED_AUDIO_EXTENSIONS and not ctype.startswith("audio/"):
                raise ValueError(f"Unsupported audio content type: {ctype}")
            last_error: Exception | None = None
            chunk_result: TranscriptionResult | None = None
            for idx, prov in enumerate(providers):
                try:
                    chunk_result = await prov.transcribe(
                        audio_bytes=audio_bytes,
                        content_type=ctype,
                        language=language,
                        prompt=clinical_prompt,
                    )
                    break
                except Exception as exc:
                    last_error = exc
                    if idx + 1 < len(providers):
                        continue
            if chunk_result is None:
                raise VoiceProviderError(
                    f"Transcription provider failure: {type(last_error).__name__ if last_error else 'UnknownError'}"
                )
            used_provider = chunk_result.provider
            used_model = chunk_result.model
            if chunk_result.text:
                parts.append(chunk_result.text)

        stitched = " ".join(parts).strip()[: s.max_transcript_chars]
        elapsed = round((time.perf_counter() - started) * 1000.0, 2)
        return TranscriptionResult(
            text=stitched,
            provider=used_provider or providers[0].name,
            model=used_model,
            language=(language or "en").strip().lower(),
            latency_ms=elapsed,
            chunks_processed=len(chunks),
        )


_DEFAULT_SERVICE = VoiceService()


def get_voice_service() -> VoiceService:
    return _DEFAULT_SERVICE
