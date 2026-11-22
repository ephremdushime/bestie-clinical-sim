import test from 'node:test';
import assert from 'node:assert/strict';
import { StethoscopeAudio } from './stethoscopeAudio.js';
import { BEDSIDE_PROCEDURES } from '../clinical/procedures.js';

test('StethoscopeAudio instantiates and safely handles missing browser AudioContext', () => {
  const audio = new StethoscopeAudio();
  assert.equal(audio.currentMode, null);
  assert.equal(typeof audio.updateListener, 'function');
  assert.equal(typeof audio.playTourniquetSnap, 'function');
  assert.equal(typeof audio.playChlorhexidineSwab, 'function');
  assert.equal(typeof audio.playIvFlashback, 'function');
  assert.equal(typeof audio.playBvmSqueeze, 'function');
  assert.equal(typeof audio.playEcgElectrodeSnap, 'function');

  // Should gracefully no-op when AudioContext is absent in Node
  audio.updateListener({ position: { x: 0, y: 1.5, z: 0 }, quaternion: { x: 0, y: 0, z: 0, w: 1 } });
  audio.playTourniquetSnap();
  audio.playChlorhexidineSwab();
  audio.playIvFlashback();
  audio.playBvmSqueeze();
  audio.playEcgElectrodeSnap();
  audio.stop();
});

test('StethoscopeAudio routes through spatial HRTF PannerNodes with mock AudioContext', () => {
  const createdPanners = [];
  const mockListener = {
    positionX: { setValueAtTime: () => {} },
    positionY: { setValueAtTime: () => {} },
    positionZ: { setValueAtTime: () => {} },
    forwardX: { setValueAtTime: () => {} },
    forwardY: { setValueAtTime: () => {} },
    forwardZ: { setValueAtTime: () => {} },
    upX: { setValueAtTime: () => {} },
    upY: { setValueAtTime: () => {} },
    upZ: { setValueAtTime: () => {} },
  };

  const MockAudioContext = class {
    constructor() {
      this.currentTime = 0;
      this.sampleRate = 44100;
      this.destination = {};
      this.listener = mockListener;
    }
    createGain() { return { gain: { value: 1, setValueAtTime() {}, linearRampToValueAtTime() {}, exponentialRampToValueAtTime() {} }, connect() {} }; }
    createBiquadFilter() { return { type: '', frequency: { value: 100, setValueAtTime() {}, linearRampToValueAtTime() {} }, Q: { value: 1, setValueAtTime() {} }, connect() {} }; }
    createPanner() {
      const p = {
        panningModel: '',
        distanceModel: '',
        positionX: { setValueAtTime: (v) => { p._x = v; } },
        positionY: { setValueAtTime: (v) => { p._y = v; } },
        positionZ: { setValueAtTime: (v) => { p._z = v; } },
        connect() {},
      };
      createdPanners.push(p);
      return p;
    }
    createOscillator() { return { type: '', frequency: { setValueAtTime() {}, exponentialRampToValueAtTime() {} }, connect() {}, start() {}, stop() {} }; }
    createBuffer(ch, size, rate) { return { getChannelData: () => new Float32Array(size) }; }
    createBufferSource() { return { buffer: null, connect() {}, start() {}, stop() {} }; }
  };

  globalThis.AudioContext = MockAudioContext;

  try {
    const audio = new StethoscopeAudio();
    audio.updateListener({
      position: { x: 0.72, y: 1.48, z: -0.95 },
      quaternion: { x: 0, y: 0.38, z: 0, w: 0.92 },
    });

    // Test spatial audio node creation
    const telemetryPanner = audio._getSpatialNode('telemetry_monitor', { x: -0.95, y: 1.55, z: 0.4 });
    assert.equal(telemetryPanner.panningModel, 'HRTF');
    assert.equal(telemetryPanner.distanceModel, 'inverse');
    assert.equal(telemetryPanner._x, -0.95);

    // Test procedural sounds execution with mocked nodes
    audio.playTourniquetSnap();
    audio.playChlorhexidineSwab();
    audio.playIvFlashback();
    audio.playBvmSqueeze();
    audio.playEcgElectrodeSnap();

    assert.ok(createdPanners.length >= 2, 'Spatial PannerNodes created for bedside positions');
  } finally {
    delete globalThis.AudioContext;
  }
});

test('BEDSIDE_PROCEDURES manifest validates OSCE Gold Standards', () => {
  const { iv_cannulation, bvm_ventilation, ecg_12_lead } = BEDSIDE_PROCEDURES;

  // IV Cannulation validation
  assert.equal(iv_cannulation.id, 'iv_cannulation');
  assert.equal(iv_cannulation.steps.length, 6);
  assert.ok(iv_cannulation.steps.some((s) => s.id === 'venipuncture_flashback'));
  assert.ok(iv_cannulation.steps.some((s) => s.id === 'release_tourniquet_sharps'));

  // BVM Ventilation validation
  assert.equal(bvm_ventilation.id, 'bvm_ventilation');
  assert.equal(bvm_ventilation.steps.length, 4);
  assert.ok(bvm_ventilation.steps.some((s) => s.id === 'ec_clamp'));
  assert.ok(bvm_ventilation.steps.some((s) => s.id === 'gentle_squeeze'));

  // 12-Lead ECG validation
  assert.equal(ecg_12_lead.id, 'ecg_12_lead');
  assert.equal(ecg_12_lead.steps.length, 5);
  assert.ok(ecg_12_lead.steps.some((s) => s.id === 'palpate_angle_of_louis'));
  assert.ok(ecg_12_lead.steps.some((s) => s.id === 'v4_then_v3'));
  assert.ok(ecg_12_lead.steps.some((s) => s.id === 'limb_leads'));
});
