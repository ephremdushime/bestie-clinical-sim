// Unified VR/Web voice pipeline backed by BVIE NeuralAudioPlayer (WP1–WP2).
// States: idle | listening | processing | responding | error
import { sharedVoicePlayer, speakViaBrowserFallback } from '../../services/voiceService.js';

export class VoiceController {
  constructor({
    onState = () => {},
    transcribe,
    speak = defaultSpeak,
    getStream = defaultStream,
    createRecorder = (s) => new MediaRecorder(s),
    minMs = 400,
    maxMs = 120000,
    timesliceMs = 10000,
    audioPlayer = sharedVoicePlayer,
  } = {}) {
    Object.assign(this, { onState, transcribe, speak, getStream, createRecorder, minMs, maxMs, timesliceMs, audioPlayer });
    this.state = 'idle';
    this.recorder = null;
    this.chunks = [];
    this.timer = null;
    this.startedAt = 0;
    this.stream = null;
  }

  _set(state, detail = '') {
    this.state = state;
    this.onState(state, detail);
  }

  async begin() {
    if (this.state === 'listening' || this.state === 'processing') return;
    this.cancelSpeech();
    try {
      this.stream = await this.getStream();
    } catch (e) {
      const denied = e && (e.name === 'NotAllowedError' || e.name === 'SecurityError');
      this._set(
        'error',
        denied
          ? 'Microphone permission denied. Use the text box or allow the microphone in browser settings.'
          : 'No microphone available. Use the text fallback.'
      );
      return;
    }
    this.chunks = [];
    this.recorder = this.createRecorder(this.stream);
    this.recorder.ondataavailable = (ev) => ev.data && ev.data.size && this.chunks.push(ev.data);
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
    this.timer = setTimeout(() => this.end(), this.maxMs);
    this.timer?.unref?.();
    this._set('listening');
  }

  cancelRecording() {
    clearTimeout(this.timer);
    this.timer = null;
    if (this.recorder) {
      try {
        this.recorder.onstop = null;
        this.recorder.stop?.();
      } catch { /* ignore */ }
      this.recorder = null;
    }
    this.stream?.getTracks?.().forEach((t) => t.stop());
    this.stream = null;
    this.chunks = [];
    this._set('idle');
  }

  // Resolves with the final text, or null if nothing usable was captured.
  end() {
    if (this.state !== 'listening' || !this.recorder) return Promise.resolve(null);
    clearTimeout(this.timer);
    const rec = this.recorder;
    this.recorder = null;
    const tooShort = Date.now() - this.startedAt < this.minMs;
    return new Promise((resolve) => {
      rec.onstop = async () => {
        this.stream?.getTracks?.().forEach((t) => t.stop());
        if (tooShort || !this.chunks.length) {
          this._set('error', 'That was too short. Hold or speak clearly while recording.');
          return resolve(null);
        }
        this._set('processing');
        try {
          const text = (await this.transcribe(new Blob(this.chunks, { type: rec.mimeType || 'audio/webm' }))) || '';
          if (!text.trim()) {
            this._set('error', 'I could not hear that clearly. Please retry or type your question.');
            return resolve(null);
          }
          resolve(text.trim());
        } catch (e) {
          this._set('error', e.message || 'Transcription failed. Please retry or type your question.');
          resolve(null);
        }
      };
      rec.stop();
    });
  }

  async respond(text, phenotype = 'black-male', options = {}) {
    this._set('responding');
    let result = null;
    try {
      result = await this.speak(text, phenotype, options);
    } catch {
      /* captions remain visible */
    }
    if (this.state === 'responding') this._set('idle');
    return result;
  }

  async speakStaffMember(text, role = 'nurse', options = {}) {
    this._set('responding');
    let result = null;
    try {
      result = await speakRole(text, role, options);
    } catch {
      /* captions remain visible */
    }
    if (this.state === 'responding') this._set('idle');
    return result;
  }

  idle() {
    this._set('idle');
  }

  cancelSpeech() {
    try { this.audioPlayer?.cancel?.(); } catch { /* ignore */ }
    try { globalThis.speechSynthesis?.cancel(); } catch { /* ignore */ }
  }
}

function defaultStream() {
  return navigator.mediaDevices.getUserMedia({ audio: true });
}

export function defaultSpeak(text, phenotype = 'black-male', options = {}) {
  const {
    caseId = null,
    emotion = 'calm',
    language = 'en',
    includeAlignment = true,
    sessionId = null,
    onStart,
    onEnd,
    onTick,
  } = options || {};
  // Prefer backend neural speech via BVIE when running in a browser with fetch/Audio;
  // automatically falls back to browser speech synthesis if server TTS is unconfigured.
  if (typeof globalThis.fetch === 'function' && typeof globalThis.Audio === 'function') {
    return sharedVoicePlayer.speak(text, {
      caseId,
      phenotype,
      emotion,
      language,
      includeAlignment,
      sessionId,
      onStart,
      onEnd,
      onTick,
    });
  }
  return speakViaBrowserFallback(text, { phenotype, language, onStart, onEnd, onTick });
}

/**
 * Spoken communication for clinical staff members (Nurse Amina, Dr. David, Dr. Eleanor Vance)
 */
export function speakRole(text, role = 'nurse', options = {}) {
  const { sessionId = null, onStart, onEnd, onTick } = options || {};
  if (typeof globalThis.fetch === 'function' && typeof globalThis.Audio === 'function') {
    return sharedVoicePlayer.speak(text, {
      role,
      sessionId,
      includeAlignment: false,
      onStart,
      onEnd,
      onTick,
    });
  }
  return speakViaBrowserFallback(text, { role, onStart, onEnd, onTick });
}

export async function transcribeViaServer(blob, headers = {}, { language = 'en' } = {}) {
  const qs = language ? `?language=${encodeURIComponent(language)}` : '';
  const r = await fetch(`/api/voice/transcribe${qs}`, {
    method: 'POST',
    headers: { 'Content-Type': blob.type || 'audio/webm', ...headers },
    body: blob,
  });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) {
    throw new Error(d.detail || `Transcription failed (${r.status})`);
  }
  return d.text || '';
}
