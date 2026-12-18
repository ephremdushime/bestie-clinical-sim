import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import * as THREE from 'three';

import {
  HEADSET_COMPATIBILITY_MATRIX,
  DEFAULT_XR_OPTIONAL_FEATURES,
  probeWebXRSupport,
  startWebXRSession,
  endWebXRSession,
  inspectManifestAssets,
} from './webxrDevice.js';
import { loadHospitalAsset, loadRawGlb, clearModelCache } from '../scene/assetLoader.js';
import { buildRealisticPatient } from '../scene/patientModel.js';
import { VrProfiler } from '../scene/profiler.js';
import {
  DEFAULT_ACCESSIBILITY_SETTINGS,
  calculateEyeHeight,
  resolveSubtitleStyle,
  handleKeyboardNavigation,
} from './accessibility.js';
import { ClinicalAdapter } from './adapter.js';

const REPO_ROOT = path.resolve(import.meta.dirname, '..', '..', '..');

test('WP-10: supported headset matrix distinguishes automated verification from pending physical-hardware validation', () => {
  assert.ok(HEADSET_COMPATIBILITY_MATRIX.length >= 5);
  const headsets = HEADSET_COMPATIBILITY_MATRIX.filter((d) => d.xrMode === 'immersive-vr');
  assert.ok(headsets.length >= 3);
  for (const hs of headsets) {
    assert.equal(hs.physicalHardwareStatus, 'pending_physical_hardware_verification');
    assert.equal(hs.pilotEligible, false);
    assert.ok(hs.targetRefreshHz >= 72);
    assert.ok(hs.drawCallBudget > 0 && hs.triangleBudget > 0);
  }
  const desktop = HEADSET_COMPATIBILITY_MATRIX.find((d) => d.deviceId === 'desktop-webgl');
  assert.equal(desktop.softwareTestStatus, 'automated_verified');
});

test('WP-10: probeWebXRSupport provides clear understandable fallbacks for unsupported/insecure/disconnected devices', async () => {
  // Insecure HTTP context
  const insecure = await probeWebXRSupport({ xr: { isSessionSupported: async () => true } }, { isSecureContext: false });
  assert.equal(insecure.vr, false);
  assert.equal(insecure.reason, 'insecure_context');
  assert.match(insecure.userMessage, /HTTPS/i);

  // Missing navigator.xr
  const missing = await probeWebXRSupport({}, { isSecureContext: true });
  assert.equal(missing.vr, false);
  assert.equal(missing.reason, 'webxr_unavailable');
  assert.equal(missing.mode, 'desktop-3d');
  assert.match(missing.userMessage, /Desktop 3D/i);

  // Headset not connected
  const noHeadset = await probeWebXRSupport({ xr: { isSessionSupported: async () => false } }, { isSecureContext: true });
  assert.equal(noHeadset.vr, false);
  assert.equal(noHeadset.reason, 'no_headset_connected');

  // Probe throws browser policy error
  const errored = await probeWebXRSupport(
    { xr: { isSessionSupported: async () => { throw new Error('Permissions-Policy blocked'); } } },
    { isSecureContext: true }
  );
  assert.equal(errored.vr, false);
  assert.equal(errored.reason, 'probe_error');
  assert.match(errored.userMessage, /Permissions-Policy/i);

  // Supported headset
  const supported = await probeWebXRSupport({ xr: { isSessionSupported: async () => true } }, { isSecureContext: true });
  assert.equal(supported.vr, true);
  assert.equal(supported.mode, 'immersive-vr');
});

test('WP-10: WebXR session creation, hand-tracking optional feature, reference-space fallback, and termination', async () => {
  let activeSession = null;
  let endCalls = 0;
  let capturedOpts = null;

  const mockSession = {
    end: async () => {
      endCalls += 1;
      activeSession = null;
    },
  };
  const mockNav = {
    xr: {
      requestSession: async (mode, opts) => {
        assert.equal(mode, 'immersive-vr');
        capturedOpts = opts;
        return mockSession;
      },
    },
  };

  let refSpaceRejectOnce = true;
  const mockRenderer = {
    xr: {
      getSession: () => activeSession,
      setReferenceSpaceType: async (type) => {
        if (type === 'local-floor' && refSpaceRejectOnce) {
          refSpaceRejectOnce = false;
          throw new Error('local-floor unsupported on seated 3DoF device');
        }
      },
      setSession: async (s) => {
        activeSession = s;
      },
    },
  };

  const started = await startWebXRSession(mockNav, mockRenderer);
  assert.equal(started.referenceSpace, 'local'); // fell back cleanly from local-floor -> local
  assert.ok(capturedOpts.optionalFeatures.includes('hand-tracking'));
  assert.ok(capturedOpts.optionalFeatures.includes('local-floor'));
  assert.equal(DEFAULT_XR_OPTIONAL_FEATURES.includes('hand-tracking'), true);

  // Re-entering while active returns existing session cleanly without double-requesting
  const duplicate = await startWebXRSession(mockNav, mockRenderer);
  assert.equal(duplicate.alreadyActive, true);

  // Reliable termination
  const ended = await endWebXRSession(mockRenderer);
  assert.equal(ended.ended, true);
  assert.equal(endCalls, 1);

  // Calling end again when already terminated is a safe no-op
  const endedAgain = await endWebXRSession(mockRenderer);
  assert.equal(endedAgain.ended, false);
  assert.equal(endedAgain.reason, 'no_active_session');
});

test('WP-10: public/models/manifest.json honesty check — does not claim photorealistic GLBs are packaged when empty', () => {
  const manifestPath = path.join(REPO_ROOT, 'public', 'models', 'manifest.json');
  const manifest = JSON.parse(fs.readFileSync(manifestPath, 'utf-8'));
  const report = inspectManifestAssets(manifest);

  assert.equal(report.packagedPatientCount, 0);
  assert.equal(report.packagedStaffCount, 0);
  assert.equal(report.hasPackagedPhotorealisticModels, false);
  assert.equal(report.activeAssetMode, 'procedural_anatomical_rig');
  assert.match(report.notice, /No photorealistic digital-human \.glb models are packaged/i);
});

test('WP-10: procedural anatomical rig scaling, positioning, and offline/failed GLB graceful fallback', async () => {
  clearModelCache();

  // Procedural rig builds with realistic human bounding dimensions and truthful rig mode
  const interactables = [];
  const patient = buildRealisticPatient(interactables, 'black-male');
  assert.ok(patient.group instanceof THREE.Object3D);
  assert.equal(patient.controller.isRiggedGlbAsset, false);
  assert.equal(patient.controller.renderMode, 'procedural_anatomical_rig');

  const box = new THREE.Box3().setFromObject(patient.group);
  const size = new THREE.Vector3();
  box.getSize(size);
  // Realistic semi-recumbent adult human envelope (neither microscopic nor giant)
  assert.ok(size.x > 0.3 && size.x < 1.5, `Unexpected avatar width ${size.x}`);
  assert.ok(size.y > 0.4 && size.y < 2.2, `Unexpected avatar height ${size.y}`);
  assert.ok(size.z > 0.4 && size.z < 2.4, `Unexpected avatar length ${size.z}`);

  // Failed/offline remote GLB load gracefully falls back to procedural builder instead of throwing
  const origNav = globalThis.navigator;
  Object.defineProperty(globalThis, 'navigator', {
    value: { onLine: false },
    configurable: true,
  });
  try {
    await assert.rejects(
      () => loadRawGlb('/models/patients/missing.glb'),
      /Offline: cannot fetch external GLB asset/i
    );
    const asset = await loadHospitalAsset('/models/patients/missing.glb', {
      fallbackBuilder: () => ({ group: new THREE.Group(), marker: 'procedural-fallback' }),
    });
    assert.equal(asset.isProcedural, true);
    assert.equal(asset.marker, 'procedural-fallback');
  } finally {
    Object.defineProperty(globalThis, 'navigator', {
      value: origNav,
      configurable: true,
    });
  }
});

test('WP-10: frame rate, memory budgets, comfort controls, and standard encounter completion under degraded network', async () => {
  // 1. Frame rate & VRAM telemetry report
  const mockRenderer = {
    info: {
      render: { calls: 78, triangles: 142000 },
      memory: { geometries: 44, textures: 18 },
    },
  };
  const profiler = new VrProfiler(mockRenderer, { targetRefreshRate: 72, drawCallBudget: 120, triangleBudget: 250000 });
  let t = 0;
  for (let i = 0; i < 144; i++) {
    t += 13.5; // ~74 FPS (within 13.88 ms Quest 3 72Hz budget)
    profiler.update(t);
  }
  const bench = profiler.getBenchmarkReport();
  assert.equal(bench.overall_status, 'PASS');
  assert.equal(bench.rendering.draw_calls_passed, true);
  assert.equal(bench.rendering.triangles_passed, true);
  assert.equal(bench.rendering.geometries_in_vram, 44);
  assert.equal(bench.rendering.textures_in_vram, 18);

  // 2. Comfort & accessibility (seated mode, snap turn, reduced motion, WCAG subtitles, keyboard navigation)
  assert.equal(DEFAULT_ACCESSIBILITY_SETTINGS.comfortVignette, true);
  assert.equal(DEFAULT_ACCESSIBILITY_SETTINGS.snapTurnAngle, 45);
  assert.equal(DEFAULT_ACCESSIBILITY_SETTINGS.reducedMotion, false);
  assert.equal(calculateEyeHeight({ seatedMode: true, heightOffset: 0 }), 1.25);
  assert.equal(resolveSubtitleStyle({ subtitleSize: 'large', subtitleContrast: 'high' }).fontSize, '21px');
  let snapped = false;
  assert.equal(handleKeyboardNavigation({ code: 'KeyQ' }, { onSnapTurnLeft: () => { snapped = true; } }), true);
  assert.equal(snapped, true);

  // 3. Complete a standard clinical encounter workflow & survive transient network failure gracefully
  let failNext = true;
  const mockFetch = async (url) => {
    if (url.endsWith('/chat') && failNext) {
      failNext = false;
      throw new TypeError('Network disconnected');
    }
    const ok = (body) => ({ ok: true, status: 200, json: async () => body });
    if (url.endsWith('/api/sessions')) {
      return ok({ session_id: 99, session_token: 'tok-vr', opening: 'Short of breath', patient: { vitals: { spo2: 88, hr: 124, rr: 32 } } });
    }
    if (url.endsWith('/chat')) return ok({ reply: 'Cough for 4 days.', state: { status: 'unstable', vitals: { spo2: 88 } } });
    if (url.endsWith('/examine')) return ok({ finding: 'Right basal crackles', state: { status: 'unstable', vitals: { spo2: 88 } } });
    if (url.endsWith('/intervene')) return ok({ label: 'High-flow oxygen', state: { status: 'stabilizing', vitals: { spo2: 95 } } });
    if (url.endsWith('/investigations')) return ok({ name: 'Chest X-ray', result: 'RLL consolidation', interpretation: 'Pneumonia' });
    if (url.endsWith('/finish')) return ok({ status: 'formative_unvalidated', score: 88, is_clinical_competency_certification: false });
    return ok({});
  };

  const adapter = new ClinicalAdapter({ baseUrl: '', fetchImpl: mockFetch });
  await adapter.start('respiratory-severe-001');
  await assert.rejects(() => adapter.ask('How long?'), (e) => e.retryable === true);
  // Session survives transient disconnect and completes cleanly on retry
  assert.equal(adapter.active, true);
  const reply = await adapter.ask('How long?');
  assert.match(reply, /4 days/);
  const exam = await adapter.examine('auscultate:right_lower');
  assert.match(exam.finding, /crackles/);
  const iv = await adapter.intervene('oxygen');
  assert.equal(iv.state.vitals.spo2, 95);
  const testRes = await adapter.order('chest-xray', 'Suspected pneumonia');
  assert.match(testRes.result, /consolidation/);
  const report = await adapter.finish({
    differential: ['Community-acquired pneumonia', 'Sepsis'],
    final_diagnosis: 'Severe pneumonia',
    management: ['High-flow oxygen', 'IV ceftriaxone'],
    reflection: 'Stabilized hypoxaemia promptly.',
  });
  assert.equal(report.status, 'formative_unvalidated');
  assert.equal(report.is_clinical_competency_certification, false);
});
