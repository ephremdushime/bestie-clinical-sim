import test from 'node:test';
import assert from 'node:assert/strict';
import { LipSyncTimelinePlayer } from './LipSyncTimelinePlayer.js';
import { DigitalHumanController } from './DigitalHumanController.js';

test('LipSyncTimelinePlayer synchronizes phoneme visemes to actual audio playback duration and RMS amplitude', () => {
  const timeline = [
    { offset_ms: 0, duration_ms: 100, viseme: 'PP', weight: 0.72 },
    { offset_ms: 100, duration_ms: 150, viseme: 'aa', weight: 0.95 },
    { offset_ms: 250, duration_ms: 100, viseme: 'SS', weight: 0.64 },
    { offset_ms: 350, duration_ms: 50, viseme: 'sil', weight: 0.0 },
  ];
  // Total timeline is 400ms; actual decoded audio duration is 800ms (2x time-warp)
  const player = new LipSyncTimelinePlayer(timeline, { alignmentMethod: 'g2p_audio_envelope_sync', emotion: 'distressed' });

  const s1 = player.sample({ currentTimeMs: 100, durationMs: 800, rmsAmplitude: 0.8 }); // maps to 50ms -> PP
  assert.equal(s1.viseme, 'PP');
  assert.equal(s1.isSpeaking, true);
  assert.ok(s1.weight > 0.3);

  const s2 = player.sample({ currentTimeMs: 300, durationMs: 800, rmsAmplitude: 0.9 }); // maps to 150ms -> aa
  assert.equal(s2.viseme, 'aa');
  assert.equal(s2.prevViseme, 'PP');
  assert.ok(s2.weight > s1.weight);

  const sEnd = player.sample({ currentTimeMs: 850, durationMs: 800, rmsAmplitude: 0.0 });
  assert.equal(sEnd.viseme, 'sil');
  assert.equal(sEnd.isSpeaking, false);
});

test('DigitalHumanController applyLipSyncFrame drives GLB morph targets & procedural jaw and resetLipSync clears all on interrupt', () => {
  let lastJaw = null;
  let talkingFlag = false;
  const mockRig = {
    getPhenotype: () => 'respiratory-severe-001',
    setTalking: (v) => { talkingFlag = v; },
    setVisemeJawDrop: (j) => { lastJaw = j; },
  };
  const ctrl = new DigitalHumanController(mockRig, { initialAppearanceId: 'respiratory-severe-001' });
  // Attach mock rigged GLB morph target mesh
  const morphMesh = {
    morphTargetDictionary: { viseme_PP: 0, viseme_aa: 1, jawOpen: 2 },
    morphTargetInfluences: [0, 0, 0],
  };
  ctrl.morphTargetMeshes = [morphMesh];

  ctrl.applyLipSyncFrame({ isSpeaking: true, viseme: 'PP', weight: 0.7, amplitude: 0.7 });
  assert.equal(talkingFlag, true);
  assert.ok(morphMesh.morphTargetInfluences[0] > 0.5);

  // Transition to 'aa' must decay previous 'PP' morph target cleanly!
  ctrl.applyLipSyncFrame({ isSpeaking: true, viseme: 'aa', prevViseme: 'PP', weight: 0.9, amplitude: 0.9 });
  assert.equal(morphMesh.morphTargetInfluences[0], 0);
  assert.ok(morphMesh.morphTargetInfluences[1] > 0.7);
  assert.ok(lastJaw > 0.02);

  // Interruption / cancellation must zero ALL viseme morph targets and jaw drop
  ctrl.resetLipSync();
  assert.equal(talkingFlag, false);
  assert.equal(lastJaw, 0);
  assert.deepEqual(morphMesh.morphTargetInfluences, [0, 0, 0]);
});
