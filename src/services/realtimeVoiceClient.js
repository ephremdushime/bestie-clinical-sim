/**
 * Bestie Voice Intelligence Engine (BVIE) — Real-Time Voice Conversation Client (WP4).
 *
 * Orchestrates natural two-way spoken conversation with:
 * - Backend transport negotiation (`/api/voice/realtime/session`)
 * - Turn-based continuous listening & barge-in interruption (`interrupt()`)
 * - Authoritative clinical dialogue grounding via `/api/voice/realtime/turn`
 * - Neural audio playback + instant cancellation + live captions + text fallback
 */
import { blobToBase64, classifyMicrophoneError } from './dictationController.js';
import { NeuralAudioPlayer, getAuthHeaders, sharedVoicePlayer } from './voiceService.js';

export class RealtimeVoiceClient {
  constructor({
    sessionId,
    caseId = null,
    language = 'en',
    onState = () => {},
    onCaption = () => {},
    onTurnComplete = () => {},
    onError = () => {},
    fetchImpl = (...a) => fetch(...a),
    audioPlayer = sharedVoicePlayer,
    getStream = () => navigator.mediaDevices.getUserMedia({ audio: true }),
    createRecorder = (s) => new MediaRecorder(s),
    silenceThreshold = 0.02,
    silenceMs = 1300,
    maxTurnMs = 30000,
  } = {}) {
    Object.assign(this, {
      sessionId,
      caseId,
      language,
      onState,
      onCaption,
      onTurnComplete,
      onError,
      fetchImpl,
      audioPlayer: audioPlayer || new NeuralAudioPlayer({ fetchImpl }),
      getStream,
      createRecorder,
      silenceThreshold,
      silenceMs,
      maxTurnMs,
    });
    this.state = 'idle'; // idle | connecting | listening | thinking | speaking | interrupted | error
    this.transport = 'turn_streaming_fallback';
    this.active = false;
    this.turnGeneration = 0;
    this.currentTurnId = null;
    this.activeAbort = null;
    this.stream = null;
    this.recorder = null;
    this.slices = [];
    this.maxTimer = null;
  }

  _set(state, detail = {}) {
    this.state = state;
    this.onState(state, detail);
  }

  async connect() {
    this._set('connecting');
    try {
      const res = await this.fetchImpl('/api/voice/realtime/session', {
        method: 'POST',
        headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify({
          session_id: this.sessionId,
          language: this.language,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(typeof data?.detail === 'string' ? data.detail : `Realtime session error (${res.status})`);
      }
      this.transport = data.transport || 'turn_streaming_fallback';
      this.active = true;
      this._set('idle', { transport: this.transport, webrtcAvailable: Boolean(data.webrtc_available) });
      return data;
    } catch (err) {
      this._set('error', { message: err?.message || 'Unable to start live voice session.' });
      this.onError(err?.message || 'Unable to start live voice session.');
      return null;
    }
  }

  /**
   * Immediately interrupt the virtual patient mid-sentence (barge-in),
   * canceling active audio playback and discarding any stale in-flight turn response.
   */
  async interrupt() {
    this.turnGeneration += 1;
    const interruptedTurnId = this.currentTurnId;
    this.currentTurnId = null;

    if (this.activeAbort) {
      try { this.activeAbort.abort(); } catch { /* ignore */ }
      this.activeAbort = null;
    }
    this.audioPlayer?.cancel?.();
    this._set('interrupted', { interruptedTurnId });
    this.onCaption({ speaker: 'system', text: 'Patient interrupted — ready for your next question.' });

    try {
      await this.fetchImpl('/api/voice/realtime/interrupt', {
        method: 'POST',
        headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify({
          session_id: this.sessionId,
          interrupted_turn_id: interruptedTurnId,
        }),
      });
    } catch {
      /* non-blocking acknowledgment */
    }
  }

  async startTurnListening() {
    if (!this.active) {
      const connected = await this.connect();
      if (!connected) return false;
    }
    // Natural barge-in: speaking while patient talks immediately interrupts the patient!
    if (this.state === 'speaking' || this.state === 'thinking') {
      await this.interrupt();
    }

    try {
      this.stream = await this.getStream();
    } catch (err) {
      const msg = classifyMicrophoneError(err);
      this._set('error', { message: msg });
      this.onError(msg);
      return false;
    }

    this.slices = [];
    this.recorder = this.createRecorder(this.stream);
    this.recorder.ondataavailable = (ev) => {
      if (ev?.data && ev.data.size > 0) this.slices.push(ev.data);
    };
    this.recorder.start();
    this.maxTimer = setTimeout(() => {
      this.finishTurnAndRespond().catch(() => {});
    }, this.maxTurnMs);
    this.maxTimer?.unref?.();
    this._set('listening');
    this.onCaption({ speaker: 'student', text: 'Listening… speak naturally or tap Send Turn.' });
    return true;
  }

  async finishTurnAndRespond({ fallbackText = null } = {}) {
    clearTimeout(this.maxTimer);
    this.maxTimer = null;

    let audioBlob = null;
    if (this.recorder) {
      const rec = this.recorder;
      this.recorder = null;
      const mimeType = rec.mimeType || 'audio/webm';
      audioBlob = await new Promise((resolve) => {
        rec.onstop = () => {
          this.stream?.getTracks?.().forEach((t) => t.stop());
          this.stream = null;
          resolve(this.slices.length ? new Blob(this.slices, { type: mimeType }) : null);
        };
        try { rec.stop(); } catch { resolve(null); }
      });
    }

    if (!audioBlob && !fallbackText) {
      this._set('idle');
      return null;
    }

    const myGen = ++this.turnGeneration;
    const turnId = `rt-turn-${Date.now()}-${myGen}`;
    this.currentTurnId = turnId;
    const abortCtrl = new AbortController();
    this.activeAbort = abortCtrl;
    this._set('thinking', { turnId });

    try {
      const payload = {
        session_id: this.sessionId,
        turn_id: turnId,
        language: this.language,
        synthesize_reply: true,
        include_alignment: true,
        interrupted_previous: myGen > 1,
      };
      if (fallbackText) {
        payload.text = fallbackText;
      } else if (audioBlob) {
        payload.audio_base64 = await blobToBase64(audioBlob);
        payload.content_type = audioBlob.type || 'audio/webm';
      }

      const res = await this.fetchImpl('/api/voice/realtime/turn', {
        method: 'POST',
        headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
        signal: abortCtrl.signal,
        body: JSON.stringify(payload),
      });
      const data = await res.json().catch(() => ({}));

      // Discard stale response if user interrupted while waiting!
      if (myGen !== this.turnGeneration || abortCtrl.signal.aborted) {
        return null;
      }

      if (!res.ok) {
        const msg = typeof data?.detail === 'string' ? data.detail : `Live voice turn failed (${res.status})`;
        this._set('error', { message: msg });
        this.onError(msg);
        return null;
      }

      this.onCaption({ speaker: 'student', text: data.student_transcript });
      this.onCaption({ speaker: 'patient', text: data.patient_reply, emotion: data.emotion });
      this.onTurnComplete(data);

      // Play response audio (or graceful browser fallback)
      this._set('speaking', { turnId, emotion: data.emotion, provider: data.voice_provider });
      if (data.audio_base64 && typeof globalThis.Audio === 'function') {
        const bin = globalThis.atob ? globalThis.atob(data.audio_base64) : Buffer.from(data.audio_base64, 'base64').toString('binary');
        const bytes = new Uint8Array(bin.length);
        for (let i = 0; i < bin.length; i += 1) bytes[i] = bin.charCodeAt(i);
        const blob = new Blob([bytes], { type: data.mime_type || 'audio/mpeg' });
        const url = typeof URL !== 'undefined' && URL.createObjectURL ? URL.createObjectURL(blob) : `data:${data.mime_type || 'audio/mpeg'};base64,${data.audio_base64}`;
        await new Promise((resolve) => {
          const audio = new Audio(url);
          this.audioPlayer.activeAudio = audio;
          const finish = () => {
            if (typeof URL !== 'undefined' && URL.revokeObjectURL) {
              try { URL.revokeObjectURL(url); } catch { /* ignore */ }
            }
            resolve();
          };
          audio.onended = finish;
          audio.onerror = finish;
          audio.play?.().catch?.(finish);
        });
      } else if (data.patient_reply) {
        await this.audioPlayer.speak(data.patient_reply, {
          caseId: this.caseId,
          emotion: data.emotion || 'calm',
          language: this.language,
          sessionId: this.sessionId,
        });
      }

      if (myGen === this.turnGeneration && this.state === 'speaking') {
        this._set('idle');
      }
      return data;
    } catch (err) {
      if (abortCtrl.signal.aborted || myGen !== this.turnGeneration) {
        return null;
      }
      const msg = err?.message || 'Live voice network error. Switch to text mode to continue seamlessly.';
      this._set('error', { message: msg });
      this.onError(msg);
      return null;
    } finally {
      if (this.activeAbort === abortCtrl) this.activeAbort = null;
    }
  }

  disconnect() {
    this.active = false;
    clearTimeout(this.maxTimer);
    this.maxTimer = null;
    if (this.recorder) {
      try { this.recorder.onstop = null; this.recorder.stop?.(); } catch { /* ignore */ }
      this.recorder = null;
    }
    this.stream?.getTracks?.().forEach((t) => t.stop());
    this.stream = null;
    if (this.activeAbort) {
      try { this.activeAbort.abort(); } catch { /* ignore */ }
      this.activeAbort = null;
    }
    this.audioPlayer?.cancel?.();
    this._set('idle');
  }
}
