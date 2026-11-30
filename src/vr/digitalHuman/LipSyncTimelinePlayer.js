/**
 * Bestie Voice Intelligence Engine (BVIE) — Audio-Synchronized Lip-Sync Timeline Player (WP5).
 *
 * Drives `DigitalHumanController` frame-by-frame against actual audio playback timing
 * (`currentTimeMs`, `durationMs`) and live Web Audio acoustic RMS amplitude.
 *
 * - Supports provider-timestamped viseme timelines (`provider_timestamps`) directly.
 * - Dynamically time-warps G2P phoneme timelines (`g2p_audio_envelope_sync`) to match actual
 *   decoded audio duration so mouth shapes never drift out of sync with spoken audio.
 * - Smoothly blends coarticulation transitions and resets cleanly to `sil` on interruption.
 */

export class LipSyncTimelinePlayer {
  constructor(timeline = [], { alignmentMethod = 'g2p_audio_envelope_sync', emotion = 'calm' } = {}) {
    this.timeline = Array.isArray(timeline) ? timeline : [];
    this.alignmentMethod = alignmentMethod;
    this.emotion = emotion;
    this.totalTimelineMs = this._computeTotalMs(this.timeline);
    this.lastViseme = 'sil';
    this.active = false;
  }

  _computeTotalMs(frames) {
    if (!frames || !frames.length) return 0;
    const last = frames[frames.length - 1];
    return Math.max(1, Number(last.offset_ms || 0) + Number(last.duration_ms || 0));
  }

  load(timeline = [], { alignmentMethod = 'g2p_audio_envelope_sync', emotion = 'calm' } = {}) {
    this.timeline = Array.isArray(timeline) ? timeline : [];
    this.alignmentMethod = alignmentMethod;
    this.emotion = emotion;
    this.totalTimelineMs = this._computeTotalMs(this.timeline);
    this.lastViseme = 'sil';
    this.active = this.timeline.length > 0;
  }

  /**
   * Sample the exact viseme & coarticulation weights for the current audio playback timestamp.
   */
  sample({ currentTimeMs = 0, durationMs = 0, rmsAmplitude = 0.6 } = {}) {
    if (!this.timeline.length || currentTimeMs < 0) {
      return {
        isSpeaking: false,
        viseme: 'sil',
        prevViseme: this.lastViseme,
        weight: 0,
        amplitude: 0,
        alignmentMethod: this.alignmentMethod,
      };
    }

    // Time-warp phoneme timeline to actual decoded audio duration when not provider-timestamped
    let mappedMs = currentTimeMs;
    if (
      this.alignmentMethod !== 'provider_timestamps' &&
      durationMs > 0 &&
      this.totalTimelineMs > 0
    ) {
      mappedMs = (currentTimeMs / durationMs) * this.totalTimelineMs;
    }

    if (mappedMs >= this.totalTimelineMs) {
      const prev = this.lastViseme;
      this.lastViseme = 'sil';
      return {
        isSpeaking: false,
        viseme: 'sil',
        prevViseme: prev,
        weight: 0,
        amplitude: 0,
        alignmentMethod: this.alignmentMethod,
      };
    }

    // Locate active frame
    let activeFrame = this.timeline[this.timeline.length - 1];
    let nextFrame = null;
    for (let i = 0; i < this.timeline.length; i += 1) {
      const f = this.timeline[i];
      const start = Number(f.offset_ms || 0);
      const end = start + Math.max(1, Number(f.duration_ms || 50));
      if (mappedMs >= start && mappedMs < end) {
        activeFrame = f;
        nextFrame = this.timeline[i + 1] || null;
        break;
      }
    }

    const viseme = activeFrame?.viseme || 'sil';
    const baseWeight = Number(activeFrame?.weight ?? (viseme === 'sil' ? 0 : 0.78));

    // Modulate jaw/mouth energy with live acoustic RMS amplitude (floor keeps articulation visible on soft consonants)
    const clampedRms = Math.min(1, Math.max(0.15, Number(rmsAmplitude ?? 0.6)));
    const emotionGain =
      this.emotion === 'distressed' || this.emotion === 'in_pain'
        ? 1.12
        : this.emotion === 'calm'
          ? 0.96
          : 1.0;

    // Smooth attack/release envelope inside the phoneme window
    const start = Number(activeFrame?.offset_ms || 0);
    const dur = Math.max(1, Number(activeFrame?.duration_ms || 50));
    const progress = Math.min(1, Math.max(0, (mappedMs - start) / dur));
    const envelope = progress < 0.15 ? progress / 0.15 : progress > 0.85 ? (1 - progress) / 0.15 : 1.0;

    const finalWeight = viseme === 'sil' ? 0 : Math.min(1.0, baseWeight * (0.45 + 0.55 * clampedRms) * emotionGain * (0.6 + 0.4 * envelope));
    const prevViseme = this.lastViseme !== viseme ? this.lastViseme : null;
    this.lastViseme = viseme;

    return {
      isSpeaking: viseme !== 'sil' && finalWeight > 0.02,
      viseme,
      prevViseme,
      nextViseme: nextFrame?.viseme || 'sil',
      weight: Number(finalWeight.toFixed(3)),
      amplitude: Number(clampedRms.toFixed(3)),
      alignmentMethod: this.alignmentMethod,
    };
  }

  reset() {
    const prev = this.lastViseme;
    this.lastViseme = 'sil';
    this.active = false;
    return { isSpeaking: false, viseme: 'sil', prevViseme: prev, weight: 0, amplitude: 0 };
  }
}
