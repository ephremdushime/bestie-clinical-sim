import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from 'three';
import { buildRealisticPatient } from '../scene/patientModel.js';
import { DigitalHumanController } from './DigitalHumanController.js';
import {
  CONTROLLED_EMOTIONS,
  PATIENT_APPEARANCE_LIBRARY,
  SUPPORTED_BREATHING_PATTERNS,
  SUPPORTED_CLINICAL_REACTIONS,
  SUPPORTED_EXPRESSIONS,
  SUPPORTED_POSTURES,
  resolvePatientProfile,
} from './patientProfiles.js';

describe('Phase 2 — Digital Human Patient System & Controller Contract', () => {
  it('defines all 12 fictional clinical scenario appearance profiles with varied ages, scales, voices, and EN/RW/FR support', () => {
    const expectedCases = [
      'malaria-001',
      'respiratory-severe-001',
      'burn-001',
      'trauma-001',
      'pregnancy-001',
      'pediatric-001',
      'acs-stemi-001',
      'dka-001',
      'peds-dehydration-001',
      'pph-001',
      'surgical-abdomen-001',
      'sepsis-urosepsis-001',
    ];

    for (const caseId of expectedCases) {
      const profile = PATIENT_APPEARANCE_LIBRARY[caseId];
      assert.ok(profile, `Missing appearance profile for ${caseId}`);
      assert.equal(profile.caseId, caseId);
      assert.ok(typeof profile.ageYears === 'number' && profile.ageYears > 0);
      assert.ok(['male', 'female'].includes(profile.sex));
      assert.ok(profile.bodyScale && profile.bodyScale.x > 0 && profile.bodyScale.y > 0);
      assert.deepEqual(profile.supportedLanguages, ['en', 'rw', 'fr']);
      assert.ok(CONTROLLED_EMOTIONS.includes(profile.baselineEmotion));
      assert.ok(SUPPORTED_EXPRESSIONS.includes(profile.baselineExpression));
      assert.ok(SUPPORTED_BREATHING_PATTERNS.includes(profile.baselineBreathingPattern));
      assert.ok(SUPPORTED_POSTURES.includes(profile.baselinePosture));
    }

    // Verify pediatric and older adult age/scale differentiation
    assert.ok(PATIENT_APPEARANCE_LIBRARY['peds-dehydration-001'].ageYears < 2);
    assert.ok(PATIENT_APPEARANCE_LIBRARY['peds-dehydration-001'].bodyScale.y < 0.55);
    assert.equal(PATIENT_APPEARANCE_LIBRARY['pediatric-001'].ageYears, 3);
    assert.equal(PATIENT_APPEARANCE_LIBRARY['sepsis-urosepsis-001'].ageYears, 68);
  });

  it('attaches DigitalHumanController to buildRealisticPatient() and truthfully reports procedural_anatomical_rig when no GLB is loaded', async () => {
    const interactables = [];
    const patient = buildRealisticPatient(interactables, 'black-male');
    assert.ok(patient.controller instanceof DigitalHumanController);
    assert.equal(patient.controller.isRiggedGlbAsset, false);
    assert.equal(patient.controller.renderMode, 'procedural_anatomical_rig');

    const loaded = await patient.controller.loadPatientAppearance('malaria-001');
    assert.equal(loaded.caseId, 'malaria-001');
    assert.equal(loaded.phenotypeKey, 'black-female');
    assert.equal(loaded.isRiggedGlbAsset, false);
    assert.equal(loaded.renderMode, 'procedural_anatomical_rig');
    assert.equal(patient.getPhenotype(), 'black-female');
  });

  it('implements all 8 required DigitalHumanController contract methods on the anatomical patient rig', async () => {
    const patient = buildRealisticPatient([], 'black-male');
    const ctrl = patient.controller;

    // 1. loadPatientAppearance
    await ctrl.loadPatientAppearance('pediatric-001');
    assert.ok(Math.abs(patient.group.scale.y - 0.60) < 1e-6);

    // 2. setExpression
    const expr = ctrl.setExpression('pain_grimace');
    assert.equal(expr, 'pain_grimace');
    assert.ok(patient.getInternalState().targetJawDrop > 0);

    // 3. setGaze
    const gazeMon = ctrl.setGaze('monitor');
    assert.equal(gazeMon.target, 'monitor');
    assert.ok(gazeMon.yaw > 0);
    const gazeCustom = ctrl.setGaze({ x: -0.5, y: 0.2 });
    assert.equal(gazeCustom.target, 'custom_coordinates');
    assert.ok(gazeCustom.yaw < 0);

    // 4. setEmotion
    const emo = ctrl.setEmotion('distressed');
    assert.equal(emo, 'distressed');
    assert.equal(ctrl.state.expression, 'dyspnoeic_gasp');

    // 5. setSpeechAnimation
    const speaking = ctrl.setSpeechAnimation(true, { viseme: 'aa', amplitude: 0.9 });
    assert.equal(speaking.isSpeaking, true);
    assert.equal(speaking.viseme, 'aa');
    assert.ok(speaking.jawOpen > 0.02);
    assert.equal(patient.getInternalState().talking, true);

    const silent = ctrl.setSpeechAnimation(false);
    assert.equal(silent.isSpeaking, false);
    assert.equal(silent.jawOpen, 0);
    assert.equal(patient.getInternalState().talking, false);

    // 6. setBreathingPattern
    const breath = ctrl.setBreathingPattern('kussmaul_deep', { respiratoryRate: 28 });
    assert.equal(breath.pattern, 'kussmaul_deep');
    assert.equal(breath.respiratoryRate, 28);
    assert.equal(breath.distress, true);
    assert.equal(patient.getInternalState().deepBreathFactor, 1.45);

    // 7. setPosture
    const post = ctrl.setPosture('leaning_forward');
    assert.equal(post.posture, 'leaning_forward');
    assert.equal(patient.getInternalState().targetTorsoTilt, -0.10);

    // 8. playClinicalReaction
    for (const reaction of SUPPORTED_CLINICAL_REACTIONS) {
      const res = ctrl.playClinicalReaction(reaction);
      assert.equal(res.reaction, reaction);
    }

    // Frame update executes cleanly
    ctrl.update(0.016, 1.0);
  });

  it('deterministically synchronizes patient appearance and animation with physiological state (Section 8.6)', () => {
    const patient = buildRealisticPatient([], 'black-male');
    const ctrl = patient.controller;

    // Deteriorating hypoxaemic febrile shock state
    const criticalSnap = ctrl.syncFromPhysiologyState({
      case_id: 'respiratory-severe-001',
      status: 'critical',
      done_interventions: [],
      vitals: {
        hr: 132,
        rr: 34,
        spo2: 82,
        temp: 39.3,
        sbp: 80,
        dbp: 48,
      },
    });

    assert.ok(criticalSnap.cyanosisLevel >= 0.8, `Expected cyanosis >= 0.8, got ${criticalSnap.cyanosisLevel}`);
    assert.ok(criticalSnap.diaphoresisLevel >= 0.8, `Expected diaphoresis >= 0.8, got ${criticalSnap.diaphoresisLevel}`);
    assert.ok(criticalSnap.pallorLevel >= 0.45, `Expected pallor >= 0.45, got ${criticalSnap.pallorLevel}`);
    assert.equal(criticalSnap.rigorsActive, true);
    assert.equal(criticalSnap.breathingPattern, 'tachypnoeic_distress');
    assert.equal(criticalSnap.emotion, 'distressed');
    assert.equal(patient.getInternalState().pulseBpm, 132);

    // Post-intervention stabilization (oxygen + fluids + antibiotics)
    const recoveredSnap = ctrl.syncFromPhysiologyState({
      case_id: 'respiratory-severe-001',
      status: 'stabilizing',
      done_interventions: ['oxygen', 'fluids', 'antibiotics'],
      vitals: {
        hr: 92,
        rr: 18,
        spo2: 97,
        temp: 37.3,
        sbp: 118,
        dbp: 74,
      },
    });

    assert.equal(recoveredSnap.oxygenActive, true);
    assert.equal(recoveredSnap.cyanosisLevel, 0);
    assert.equal(recoveredSnap.pallorLevel, 0);
    assert.equal(recoveredSnap.rigorsActive, false);
    assert.equal(recoveredSnap.breathingPattern, 'normal_vesicular');
    assert.equal(recoveredSnap.emotion, 'relieved');

    // DKA Kussmaul acidosis pattern check
    const dkaSnap = ctrl.syncFromPhysiologyState({
      case_id: 'dka-001',
      status: 'unstable',
      done_interventions: [],
      vitals: { hr: 118, rr: 28, spo2: 98, temp: 36.8, sbp: 102, dbp: 66 },
    });
    assert.equal(dkaSnap.breathingPattern, 'kussmaul_deep');
  });

  it('binds morph targets and skeletal AnimationMixer when a rigged GLB/GLTF scene is provided', async () => {
    const patient = buildRealisticPatient([], 'white-female');
    const ctrl = patient.controller;

    // Create a mock rigged GLTF scene with morphTargetDictionary and an animation clip
    const mockScene = new THREE.Group();
    const headMesh = new THREE.Mesh(new THREE.BoxGeometry(0.1, 0.1, 0.1), new THREE.MeshStandardMaterial());
    headMesh.morphTargetDictionary = {
      expr_pain_grimace: 0,
      expr_neutral: 1,
      viseme_aa: 2,
      jawOpen: 3,
      eyeLookOutLeft: 4,
    };
    headMesh.morphTargetInfluences = [0, 0, 0, 0, 0];
    mockScene.add(headMesh);

    const track = new THREE.NumberKeyframeTrack('.position[0]', [0, 1], [0, 0.05]);
    const coughClip = new THREE.AnimationClip('cough', 1.0, [track]);

    const res = await ctrl.loadPatientAppearance('sepsis-urosepsis-001', {
      glbUrl: '/models/patients/beatrice-rigged.glb',
      gltfObject: { scene: mockScene, animations: [coughClip] },
    });

    assert.equal(res.isRiggedGlbAsset, true);
    assert.equal(res.renderMode, 'rigged_glb_asset');

    ctrl.setExpression('pain_grimace');
    assert.equal(headMesh.morphTargetInfluences[0], 1.0);
    assert.equal(headMesh.morphTargetInfluences[1], 0.0);

    ctrl.setSpeechAnimation(true, { viseme: 'aa', amplitude: 0.8 });
    assert.equal(headMesh.morphTargetInfluences[2], 0.8);
    assert.ok(headMesh.morphTargetInfluences[3] > 0.4);

    ctrl.setGaze('monitor');
    assert.ok(headMesh.morphTargetInfluences[4] > 0);

    ctrl.playClinicalReaction('cough');
    ctrl.update(0.1, 0.1);
  });

  it('resolvePatientProfile falls back gracefully for phenotype keys and unknown IDs', () => {
    const byPheno = resolvePatientProfile('white-female');
    assert.equal(byPheno.phenotypeKey, 'white-female');
    const fallback = resolvePatientProfile('non-existent-case-999');
    assert.equal(fallback.caseId, 'respiratory-severe-001');
  });
});
