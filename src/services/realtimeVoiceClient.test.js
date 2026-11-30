import test from 'node:test';
import assert from 'node:assert/strict';
import { RealtimeVoiceClient } from './realtimeVoiceClient.js';

test('RealtimeVoiceClient connects, completes grounded turn with captions, and supports barge-in interruption', async () => {
  const states = [];
  const captions = [];
  let cancelledCount = 0;

  const fakePlayer = {
    activeAudio: null,
    cancel() { cancelledCount += 1; },
    async speak() { return { engine: 'browser_fallback' }; },
  };

  const fakeFetch = async (url, init) => {
    if (url === '/api/voice/realtime/session') {
      return {
        ok: true,
        status: 200,
        json: async () => ({ transport: 'turn_streaming_fallback', webrtc_available: false }),
      };
    }
    if (url === '/api/voice/realtime/turn') {
      const body = JSON.parse(init.body);
      return {
        ok: true,
        status: 200,
        json: async () => ({
          turn_id: body.turn_id,
          student_transcript: body.text || 'When did your cough start?',
          patient_reply: 'The cough began four days ago.',
          emotion: 'distressed',
          voice_provider: 'browser_fallback',
          clinical_authority: 'backend_patient_engine',
        }),
      };
    }
    if (url === '/api/voice/realtime/interrupt') {
      return { ok: true, status: 200, json: async () => ({ interrupted: true }) };
    }
    throw new Error(`Unexpected URL: ${url}`);
  };

  const client = new RealtimeVoiceClient({
    sessionId: 9,
    caseId: 'respiratory-severe-001',
    onState: (s) => states.push(s),
    onCaption: (c) => captions.push(c),
    fetchImpl: fakeFetch,
    audioPlayer: fakePlayer,
  });

  const session = await client.connect();
  assert.equal(session.transport, 'turn_streaming_fallback');

  const turn = await client.finishTurnAndRespond({ fallbackText: 'When did your cough start?' });
  assert.equal(turn.patient_reply, 'The cough began four days ago.');
  assert.ok(captions.some((c) => c.speaker === 'patient' && c.text.includes('four days ago')));

  // Barge-in interruption must cancel audio player and increment turn generation
  const prevGen = client.turnGeneration;
  await client.interrupt();
  assert.equal(client.turnGeneration, prevGen + 1);
  assert.ok(cancelledCount >= 1);
  assert.equal(states.at(-1), 'interrupted');

  client.disconnect();
  assert.equal(client.state, 'idle');
});
