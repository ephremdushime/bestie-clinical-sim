/**
 * Bestie Voice Intelligence Engine (BVIE) — Shared Long-Form Speech Dictation Controller (WP2).
 *
 * Used across React web clinical encounters, Three.js virtual hospital, and Meta Quest browser.
 *
 * Mandatory safety invariant:
 * - Captures, chunks, and transcribes speech via `/api/voice/dictation/transcribe`.
 * - ALWAYS returns transcribed text for explicit student review & approval (`approvalRequired: true`).
 * - NEVER auto-submits dictated content directly to `/chat`, clinical notes, SBAR, or exam routes.
 */
import { getAuthHeaders } from './voiceService.js';

export const SUPPORTED_DICTATION_LANGUAGES = [
  { code: 'en', label: 'English (Primary)', status: 'primary' },
  { code: 'rw', label: 'Kinyarwanda (Draft pathway)', status: 'draft' },
  { code: 'fr', label: 'French (Draft pathway)', status: 'draft' },
];

/**
 * Invoke backend WP3 Clinical Transcription Correction Service (`/api/voice/correct`).
 * Never submits to clinical endpoints; returns corrected text, material changes, and
 * medication/dosage/negation confirmation flags for explicit student approval.
 */
export async function requestClinicalCorrection({
  rawTranscript,
  language = 'en',
  clinicalContext = 'patient_question',
  mode = 'practice',
  sessionId = null,
  fetchImpl = (...a) => fetch(...a),
}) {
  const res = await fetchImpl('/api/voice/correct', {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify({
      raw_transcript: rawTranscript,
      language,
      clinical_context: clinicalContext,
      mode,
      session_id: sessionId,
    }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(typeof data?.detail === 'string' ? data.detail : `Clinical correction failed (${res.status})`);
  }
  return {
    originalTranscript: data.original_transcript || rawTranscript,
    correctedTranscript: data.corrected_transcript || rawTranscript,
    materialChanges: data.material_changes || [],
    uncertainTerms: data.uncertain_terms || [],
    safetyChecks: data.safety_checks || null,
    approvalRequired: true,
  };
}

export async function blobToBase64(blob) {
  if (blob && typeof blob.arrayBuffer === 'function') {
    const buf = await blob.arrayBuffer();
    const bytes = new Uint8Array(buf);
    if (typeof Buffer !== 'undefined') {
      return Buffer.from(bytes).toString('base64');
    }
    let binary = '';
    const step = 0x8000;
    for (let i = 0; i < bytes.length; i += step) {
      binary += String.fromCharCode(...bytes.subarray(i, i + step));
    }
    return btoa(binary);
  }
  return '';
}

export function classifyMicrophoneError(err) {
  const name = err?.name || '';
  if (name === 'NotAllowedError' || name === 'SecurityError' || name === 'PermissionDeniedError') {
    return 'Microphone permission was denied. Allow microphone access in browser settings or continue with text input.';
  }
  if (name === 'NotFoundError' || name === 'DevicesNotFoundError') {
    return 'No microphone was detected on this device. Connect a microphone or continue with text input.';
  }
  if (name === 'NotReadableError' || name === 'TrackStartError') {
    return 'Microphone is currently busy in another application. Close other audio apps and retry.';
  }
  return err?.message || 'Unable to access microphone. Please retry or use text input.';
}

/**
 * Group MediaRecorder slices into upload-safe blobs (<= maxChunkBytes each) so long-form
 * multi-minute clinical histories & notes stay well under per-request provider limits.
 */
export function groupAudioSlices(slices, { mimeType = 'audio/webm', maxChunkBytes = 4 * 1024 * 1024 } = {}) {
  const groups = [];
  let current = [];
  let currentSize = 0;

  for (const slice of slices || []) {
    const size = Number(slice?.size || 0);
    if (size <= 0) continue;
    if (current.length > 0 && currentSize + size > maxChunkBytes) {
      groups.push(new Blob(current, { type: mimeType }));
      current = [];
      currentSize = 0;
    }
    current.push(slice);
    currentSize += size;
  }
  if (current.length > 0) {
    groups.push(new Blob(current, { type: mimeType }));
  }
  return groups;
}

export class DictationController {
  constructor({
    onState = () => {},
    onLevel = () => {},
    fetchImpl = (...a) => fetch(...a),
    getStream = () => navigator.mediaDevices.getUserMedia({ audio: true }),
    createRecorder = (s) => new MediaRecorder(s),
    minMs = 350,
    maxMs = 300000, // 5 minutes long-form clinical dictation
    timesliceMs = 15000,
    maxChunkBytes = 4 * 1024 * 1024,
  } = {}) {
    Object.assign(this, {
      onState,
      onLevel,
      fetchImpl,
      getStream,
      createRecorder,
      minMs,
      maxMs,
      timesliceMs,
      maxChunkBytes,
    });
    this.state = 'idle';
    this.stream = null;
    this.recorder = null;
    this.slices = [];
    this.startedAt = 0;
    this.maxTimer = null;
    this.tickTimer = null;
    this.activeAbort = null;
    this.lastAudioGroups = null;
    this.lastOptions = {};
    this.audioCtx = null;
    this.levelRaf = null;
  }

  _set(state, detail = {}) {
    this.state = state;
    this.onState(state, detail);
  }

  _cleanupStream() {
    clearTimeout(this.maxTimer);
    clearInterval(this.tickTimer);
    this.maxTimer = null;
    this.tickTimer = null;
    if (this.levelRaf !== null) {
      globalThis.cancelAnimationFrame?.(this.levelRaf);
      this.levelRaf = null;
    }
    if (this.audioCtx?.close) {
      try { this.audioCtx.close(); } catch { /* ignore */ }
      this.audioCtx = null;
    }
    if (this.stream) {
      try { this.stream.getTracks?.().forEach((t) => t.stop()); } catch { /* ignore */ }
      this.stream = null;
    }
  }

  async start(options = {}) {
    if (this.state === 'listening' || this.state === 'processing' || this.state === 'requesting_mic') {
      return false;
    }
    this.lastOptions = {
      language: options.language || 'en',
      clinicalContext: options.clinicalContext || 'patient_question',
      sessionId: options.sessionId ?? null,
      provider: options.provider || null,
    };
    this._set('requesting_mic', { elapsedSeconds: 0 });
    try {
      this.stream = await this.getStream();
    } catch (err) {
      this._set('error', { message: classifyMicrophoneError(err), retryable: true });
      return false;
    }

    this.slices = [];
    this.lastAudioGroups = null;
    try {
      this.recorder = this.createRecorder(this.stream);
    } catch (err) {
      this._cleanupStream();
      this._set('error', { message: err?.message || 'Audio recording is not supported in this browser.', retryable: false });
      return false;
    }

    this.recorder.ondataavailable = (ev) => {
      if (ev?.data && ev.data.size > 0) this.slices.push(ev.data);
    };

    try {
      if (this.timesliceMs && this.recorder.start.length >= 1) {
        this.recorder.start(this.timesliceMs);
      } else {
        this.recorder.start();
      }
    } catch {
      this.recorder.start();
    }

    this.startedAt = Date.now();
    this.maxTimer = setTimeout(() => {
      this.stop().catch(() => {});
    }, this.maxMs);
    this.maxTimer?.unref?.();
    this.tickTimer = setInterval(() => {
      if (this.state === 'listening') {
        const elapsedSeconds = Math.floor((Date.now() - this.startedAt) / 1000);
        this.onState('listening', { elapsedSeconds, chunksCaptured: this.slices.length });
      }
    }, 500);
    this.tickTimer?.unref?.();

    // Optional live mic level meter when Web Audio API is present
    try {
      const AudioCtx = globalThis.AudioContext || globalThis.webkitAudioContext;
      if (AudioCtx && typeof this.stream?.getAudioTracks === 'function') {
        this.audioCtx = new AudioCtx();
        const src = this.audioCtx.createMediaStreamSource(this.stream);
        const analyser = this.audioCtx.createAnalyser();
        analyser.fftSize = 128;
        src.connect(analyser);
        const buf = new Uint8Array(analyser.fftSize);
        const pollLevel = () => {
          if (this.state !== 'listening') return;
          analyser.getByteTimeDomainData(buf);
          let sq = 0;
          for (let i = 0; i < buf.length; i += 1) {
            const n = (buf[i] - 128) / 128;
            sq += n * n;
          }
          this.onLevel(Math.min(1, Math.sqrt(sq / buf.length) * 3.5));
          this.levelRaf = globalThis.requestAnimationFrame?.(pollLevel) ?? null;
        };
        pollLevel();
      }
    } catch {
      /* ignore level meter failure */
    }

    this._set('listening', { elapsedSeconds: 0, chunksCaptured: 0 });
    return true;
  }

  cancel() {
    if (this.activeAbort) {
      try { this.activeAbort.abort(); } catch { /* ignore */ }
      this.activeAbort = null;
    }
    if (this.recorder) {
      try {
        this.recorder.onstop = null;
        this.recorder.stop?.();
      } catch { /* ignore */ }
      this.recorder = null;
    }
    this._cleanupStream();
    this.slices = [];
    this.lastAudioGroups = null;
    this.onLevel(0);
    this._set('idle', { cancelled: true });
  }

  async _uploadGroups(groups) {
    const abortCtrl = new AbortController();
    this.activeAbort = abortCtrl;
    this._set('processing', { chunksCount: groups.length });

    try {
      const encodedChunks = [];
      for (const blob of groups) {
        encodedChunks.push({
          audio_base64: await blobToBase64(blob),
          content_type: blob.type || 'audio/webm',
        });
      }

      const res = await this.fetchImpl('/api/voice/dictation/transcribe', {
        method: 'POST',
        headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
        signal: abortCtrl.signal,
        body: JSON.stringify({
          chunks: encodedChunks,
          language: this.lastOptions.language || 'en',
          clinical_context: this.lastOptions.clinicalContext || 'patient_question',
          session_id: this.lastOptions.sessionId ?? null,
          provider: this.lastOptions.provider || null,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        const msg = typeof data?.detail === 'string'
          ? data.detail
          : (data?.detail?.message || `Transcription failed (${res.status}).`);
        this._set('error', { message: msg, status: res.status, retryable: true });
        return null;
      }

      const rawText = String(data.raw_transcript || '').trim();
      if (!rawText) {
        this._set('error', { message: 'No clear speech was detected. Please retry or type manually.', retryable: true });
        return null;
      }

      const result = {
        rawTranscript: rawText,
        language: data.language || this.lastOptions.language || 'en',
        clinicalContext: data.clinical_context || this.lastOptions.clinicalContext || 'patient_question',
        provider: data.provider || 'unknown',
        chunksProcessed: data.chunks_processed || groups.length,
        latencyMs: data.latency_ms || 0,
        approvalRequired: true, // Mandatory safety gate: never auto-submit!
      };
      this._set('review_ready', result);
      return result;
    } catch (err) {
      if (abortCtrl.signal.aborted) {
        this._set('idle', { cancelled: true });
        return null;
      }
      this._set('error', { message: err?.message || 'Network error during transcription. Retry or type manually.', retryable: true });
      return null;
    } finally {
      if (this.activeAbort === abortCtrl) this.activeAbort = null;
    }
  }

  async retryLastTranscription() {
    if (!this.lastAudioGroups || !this.lastAudioGroups.length) {
      return null;
    }
    return this._uploadGroups(this.lastAudioGroups);
  }

  stop() {
    if (this.state !== 'listening' || !this.recorder) {
      return Promise.resolve(null);
    }
    const rec = this.recorder;
    this.recorder = null;
    const elapsedMs = Date.now() - this.startedAt;
    const mimeType = rec.mimeType || 'audio/webm';

    return new Promise((resolve) => {
      rec.onstop = async () => {
        this._cleanupStream();
        this.onLevel(0);
        if (elapsedMs < this.minMs || !this.slices.length) {
          this._set('error', { message: 'Recording was too short. Speak clearly and try again.', retryable: true });
          return resolve(null);
        }
        const groups = groupAudioSlices(this.slices, { mimeType, maxChunkBytes: this.maxChunkBytes });
        this.lastAudioGroups = groups;
        const result = await this._uploadGroups(groups);
        resolve(result);
      };
      try {
        rec.stop();
      } catch {
        this._cleanupStream();
        this._set('error', { message: 'Recording stopped unexpectedly. Please retry.', retryable: true });
        resolve(null);
      }
    });
  }
}
