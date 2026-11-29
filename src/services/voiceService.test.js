import test from 'node:test';
import assert from 'node:assert/strict';
import { NeuralAudioPlayer, sanitizeSpokenText } from './voiceService.js';

function createFakeAudio() {
  const created = [];
  const factory = (src) => {
    const audio = {
      src,
      currentTime: 0,
      duration: 1.5,
      paused: false,
      onended: null,
      onerror: null,
      play() {
        setTimeout(() => {
          if (!this.paused) {
            this.currentTime = 1.5;
            this.onended?.();
          }
        }, 5);
        return Promise.resolve();
      },
      pause() {
        this.paused = true;
      },
    };
    created.push(audio);
    return audio;
  };
  return { factory, created };
}

test('sanitizeSpokenText strips stage directions while preserving clinical measurements', () => {
  const cleaned = sanitizeSpokenText('*Coughs weakly* My SpO2 was 88% and I took 500 mg.');
  assert.equal(cleaned, 'My SpO2 was 88% and I took 500 mg.');
});

test('NeuralAudioPlayer synthesizes via backend neural TTS, caches repeat turns, and reports playback lifecycle', async () => {
  let fetchCalls = 0;
  const fakeFetch = async (url, init) => {
    fetchCalls += 1;
    assert.equal(url, '/api/voice/synthesize');
    const body = JSON.parse(init.body);
    assert.equal(body.case_id, 'respiratory-severe-001');
    return {
      ok: true,
      status: 200,
      json: async () => ({
        audio_base64: Buffer.from('FAKE-MP3-AUDIO').toString('base64'),
        mime_type: 'audio/mpeg',
        provider: 'openai',
        model: 'gpt-4o-mini-tts',
        voice_id: 'ash',
        profile_id: 'patient_male_adult',
        cached: false,
        alignment: null,
      }),
    };
  };

  const { factory, created } = createFakeAudio();
  const player = new NeuralAudioPlayer({ fetchImpl: fakeFetch, createAudio: factory });

  let startedMeta = null;
  let endedMeta = null;
  const first = await player.speak('My chest hurts when I breathe in.', {
    caseId: 'respiratory-severe-001',
    onStart: (m) => { startedMeta = m; },
    onEnd: (m) => { endedMeta = m; },
  });

  assert.equal(first.engine, 'neural');
  assert.equal(first.provider, 'openai');
  assert.equal(first.profileId, 'patient_male_adult');
  assert.equal(startedMeta.engine, 'neural');
  assert.equal(endedMeta.interrupted, false);
  assert.equal(fetchCalls, 1);
  assert.equal(created.length, 1);

  // Repeat identical synthesis should hit client cache without calling backend again
  const second = await player.speak('My chest hurts when I breathe in.', {
    caseId: 'respiratory-severe-001',
  });
  assert.equal(second.cached, true);
  assert.equal(fetchCalls, 1);

  player.dispose();
});

test('NeuralAudioPlayer falls back cleanly when server neural TTS returns 503 unconfigured', async () => {
  const fakeFetch = async () => ({
    ok: false,
    status: 503,
    json: async () => ({
      detail: { message: 'No neural TTS provider configured.', fallback: 'browser_tts' },
    }),
  });
  const { factory } = createFakeAudio();
  const player = new NeuralAudioPlayer({ fetchImpl: fakeFetch, createAudio: factory, allowBrowserFallback: true });

  const res = await player.speak('Doctor, repeat SpO2 is 94%.', { role: 'nurse' });
  assert.ok(res.engine === 'browser_fallback' || res.engine === 'silent_caption_fallback');
  player.dispose();
});

test('NeuralAudioPlayer cancel() immediately interrupts active playback', async () => {
  const fakeFetch = async () => ({
    ok: true,
    status: 200,
    json: async () => ({
      audio_base64: Buffer.from('FAKE-MP3-LONG').toString('base64'),
      mime_type: 'audio/mpeg',
      provider: 'elevenlabs',
      voice_id: '21m00Tcm4TlvDq8ikWAM',
      profile_id: 'patient_female_adult',
    }),
  });

  let audioRef = null;
  const hangingAudioFactory = (src) => {
    audioRef = {
      src,
      currentTime: 0,
      duration: 10,
      paused: false,
      onended: null,
      onerror: null,
      play() { return Promise.resolve(); },
      pause() { this.paused = true; },
    };
    return audioRef;
  };

  const player = new NeuralAudioPlayer({ fetchImpl: fakeFetch, createAudio: hangingAudioFactory });
  const playPromise = player.speak('Long patient narrative...', { caseId: 'malaria-001' });
  await new Promise((r) => setTimeout(r, 10));
  player.cancel();
  const outcome = await playPromise;
  assert.equal(outcome.interrupted, true);
  assert.equal(audioRef.paused, true);
  player.dispose();
});
