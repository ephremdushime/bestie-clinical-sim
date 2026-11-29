import test from 'node:test';
import assert from 'node:assert/strict';
import { DictationController, classifyMicrophoneError, groupAudioSlices } from './dictationController.js';

function fakeRecorder(slicesToEmit = [new Blob(['part-one-audio']), new Blob(['part-two-audio'])]) {
  return () => ({
    mimeType: 'audio/webm',
    ondataavailable: null,
    onstop: null,
    start() {
      for (const s of slicesToEmit) {
        setTimeout(() => this.ondataavailable?.({ data: s }), 0);
      }
    },
    stop() {
      setTimeout(() => this.onstop?.(), 5);
    },
  });
}

const fakeStream = () => ({
  stopped: false,
  getTracks() {
    return [{ stop: () => { this.stopped = true; } }];
  },
});

test('groupAudioSlices splits long-form recordings cleanly into bounded upload chunks', () => {
  const s1 = new Blob(['a'.repeat(60)]);
  const s2 = new Blob(['b'.repeat(60)]);
  const s3 = new Blob(['c'.repeat(60)]);
  const grouped = groupAudioSlices([s1, s2, s3], { mimeType: 'audio/webm', maxChunkBytes: 100 });
  assert.equal(grouped.length, 3);
  const combined = groupAudioSlices([s1, s2, s3], { mimeType: 'audio/webm', maxChunkBytes: 130 });
  assert.equal(combined.length, 2);
});

test('DictationController captures multi-chunk dictation and ALWAYS requires approval (never auto-submits)', async () => {
  const states = [];
  let submittedPayload = null;
  const fakeFetch = async (url, init) => {
    assert.equal(url, '/api/voice/dictation/transcribe');
    submittedPayload = JSON.parse(init.body);
    return {
      ok: true,
      status: 200,
      json: async () => ({
        raw_transcript: 'Patient denies chest pain, started 500 mg levofloxacin IV.',
        language: 'en',
        clinical_context: 'clinical_note',
        provider: 'openai',
        chunks_processed: submittedPayload.chunks.length,
        latency_ms: 140,
        approval_required: true,
      }),
    };
  };

  const stream = fakeStream();
  const ctrl = new DictationController({
    onState: (s) => states.push(s),
    fetchImpl: fakeFetch,
    getStream: async () => stream,
    createRecorder: fakeRecorder(),
    minMs: 0,
    maxChunkBytes: 16, // force 2 chunks
  });

  const started = await ctrl.start({ language: 'en', clinicalContext: 'clinical_note', sessionId: 42 });
  assert.equal(started, true);
  await new Promise((r) => setTimeout(r, 10));

  const result = await ctrl.stop();
  assert.ok(result);
  assert.equal(result.approvalRequired, true);
  assert.equal(result.chunksProcessed, 2);
  assert.equal(submittedPayload.session_id, 42);
  assert.equal(submittedPayload.language, 'en');
  assert.equal(stream.stopped, true);
  assert.equal(states.at(-1), 'review_ready');
});

test('DictationController supports retry after transient server failure and clean cancellation', async () => {
  let attempt = 0;
  const fakeFetch = async () => {
    attempt += 1;
    if (attempt === 1) {
      return { ok: false, status: 502, json: async () => ({ detail: 'Upstream busy' }) };
    }
    return {
      ok: true,
      status: 200,
      json: async () => ({ raw_transcript: 'Repeat SpO2 is 94 percent.', language: 'en', chunks_processed: 1 }),
    };
  };

  const ctrl = new DictationController({
    fetchImpl: fakeFetch,
    getStream: async () => fakeStream(),
    createRecorder: fakeRecorder([new Blob(['voice-bytes'])]),
    minMs: 0,
  });

  await ctrl.start({ language: 'en', clinicalContext: 'patient_question' });
  await new Promise((r) => setTimeout(r, 10));
  const first = await ctrl.stop();
  assert.equal(first, null);
  assert.equal(ctrl.state, 'error');

  const retried = await ctrl.retryLastTranscription();
  assert.equal(retried.rawTranscript, 'Repeat SpO2 is 94 percent.');
  assert.equal(ctrl.state, 'review_ready');

  ctrl.cancel();
  assert.equal(ctrl.state, 'idle');
});

test('classifyMicrophoneError maps NotAllowedError and NotFoundError to actionable clinical fallback hints', () => {
  assert.match(classifyMicrophoneError({ name: 'NotAllowedError' }), /permission was denied/i);
  assert.match(classifyMicrophoneError({ name: 'NotFoundError' }), /no microphone/i);
});
