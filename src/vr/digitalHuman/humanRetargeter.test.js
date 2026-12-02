import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from 'three';
import {
  ARKIT_EXPRESSION_MAP,
  ARKIT_VISEME_MAP,
  inspectHumanoidGlb,
  fitAndPoseHumanoidOnBed,
  fitAndPoseStandingStaff,
  applyVisemeToGlb,
  applyExpressionToGlb,
} from './humanRetargeter.js';
import { buildRealisticPatient } from '../scene/patientModel.js';
import { SUPPORTED_EXPRESSIONS } from './patientProfiles.js';

function createMockHumanoidGlb({ prefix = 'mixamorig', height = 1.8, includeArkit = true } = {}) {
  const root = new THREE.Group();
  const bodyMesh = new THREE.Mesh(
    new THREE.BoxGeometry(0.45, height, 0.25),
    new THREE.MeshStandardMaterial()
  );
  bodyMesh.position.y = height / 2;

  if (includeArkit) {
    bodyMesh.morphTargetDictionary = {
      jawOpen: 0,
      mouthFunnel: 1,
      mouthPucker: 2,
      mouthClose: 3,
      mouthStretchLeft: 4,
      mouthStretchRight: 5,
      browDownLeft: 6,
      browDownRight: 7,
      browInnerUp: 8,
      eyeSquintLeft: 9,
      eyeSquintRight: 10,
      eyeBlinkLeft: 11,
      eyeBlinkRight: 12,
      mouthSmileLeft: 13,
      mouthSmileRight: 14,
      viseme_O: 15,
    };
    bodyMesh.morphTargetInfluences = new Array(16).fill(0);
  }
  root.add(bodyMesh);

  const boneNames = [
    'Hips',
    'Spine',
    'Spine1',
    'Spine2',
    'Neck',
    'Head',
    'LeftArm',
    'RightArm',
    'LeftForeArm',
    'RightForeArm',
    'LeftUpLeg',
    'RightUpLeg',
    'LeftLeg',
    'RightLeg',
  ];
  const bones = {};
  for (const bName of boneNames) {
    const bone = new THREE.Bone();
    bone.name = `${prefix}${bName}`;
    bones[bName] = bone;
    root.add(bone);
  }

  return { root, bodyMesh, bones };
}

describe('Phase B — Photorealistic Humanoid GLB Retargeter & ARKit 52 Mapping', () => {
  it('auto-detects Mixamo, Avaturn/RPM, and Blender Rigify bone conventions and ARKit blendshapes', () => {
    const mixamo = createMockHumanoidGlb({ prefix: 'mixamorig' });
    const infoMixamo = inspectHumanoidGlb(mixamo.root);
    assert.equal(infoMixamo.hasHumanoidRig, true);
    assert.equal(infoMixamo.hasArkitMorphs, true);
    assert.equal(infoMixamo.hasOculusVisemes, true);
    assert.ok(infoMixamo.bones.hips);
    assert.ok(infoMixamo.bones.head);
    assert.ok(infoMixamo.bones.leftArm);
    assert.ok(infoMixamo.bones.rightUpLeg);
    assert.ok(infoMixamo.restBoneQuaternions.hips instanceof THREE.Quaternion);

    const avaturn = createMockHumanoidGlb({ prefix: '' });
    const infoAvaturn = inspectHumanoidGlb(avaturn.root);
    assert.equal(infoAvaturn.hasHumanoidRig, true);
    assert.ok(infoAvaturn.bones.spine2);
    assert.ok(infoAvaturn.bones.neck);

    // Blender Rigify / MPFB2 naming convention
    const blenderRoot = new THREE.Group();
    for (const name of ['pelvis', 'spine.001', 'spine.002', 'neck', 'head', 'upper_arm.L', 'upper_arm.R', 'thigh.L', 'thigh.R']) {
      const b = new THREE.Bone();
      b.name = name;
      blenderRoot.add(b);
    }
    const infoBlender = inspectHumanoidGlb(blenderRoot);
    assert.equal(infoBlender.hasHumanoidRig, true);
    assert.ok(infoBlender.bones.hips);
    assert.ok(infoBlender.bones.leftArm);
    assert.ok(infoBlender.bones.rightUpLeg);
  });

  it('normalizes humanoid height and retargets T-pose bones into semi-recumbent bed posture and standing staff posture', () => {
    const { root } = createMockHumanoidGlb({ prefix: '', height: 2.0 });
    const rigInfo = inspectHumanoidGlb(root);
    const bedFit = fitAndPoseHumanoidOnBed(root, rigInfo, {
      posture: 'semi_recumbent',
      targetHeight: 1.68,
    });

    assert.ok(Math.abs(bedFit.scaleFactor - 0.84) < 0.02);
    assert.ok(bedFit.posedBones >= 8);
    assert.ok(Math.abs(root.rotation.x - (-0.55)) < 1e-6);
    assert.notEqual(rigInfo.bones.leftArm.quaternion.z, 0);
    assert.notEqual(rigInfo.bones.leftUpLeg.quaternion.x, 0);

    // Standing staff fitting grounds feet at y = 0 and relaxes arms
    const staff = createMockHumanoidGlb({ prefix: '', height: 1.9 });
    const staffInfo = inspectHumanoidGlb(staff.root);
    const standFit = fitAndPoseStandingStaff(staff.root, staffInfo, { targetHeight: 1.72 });
    assert.ok(Math.abs(standFit.scaleFactor - (1.72 / 1.9)) < 0.02);
    assert.ok(standFit.posedBones >= 4);
    assert.ok(Math.abs(staff.root.position.y) < 0.02);
  });

  it('maps all 15 BVIE visemes and clinical expressions cleanly onto ARKit 52 morph targets and resets cleanly', () => {
    const { root, bodyMesh } = createMockHumanoidGlb({ prefix: '' });
    const rigInfo = inspectHumanoidGlb(root);

    // Verify full viseme coverage
    for (const viseme of ['sil', 'aa', 'E', 'I', 'O', 'U', 'PP', 'FF', 'TH', 'DD', 'kk', 'CH', 'SS', 'nn', 'RR']) {
      assert.ok(viseme in ARKIT_VISEME_MAP, `Missing ARKit viseme mapping for ${viseme}`);
    }
    for (const expr of SUPPORTED_EXPRESSIONS) {
      assert.ok(expr in ARKIT_EXPRESSION_MAP, `Missing ARKit expression mapping for ${expr}`);
    }

    // Apply 'O' viseme -> drives viseme_O, jawOpen, mouthFunnel, mouthPucker
    applyVisemeToGlb(rigInfo.morphMeshes, 'O', 0.9, 0.5);
    assert.ok(bodyMesh.morphTargetInfluences[bodyMesh.morphTargetDictionary.viseme_O] > 0.85);
    assert.ok(bodyMesh.morphTargetInfluences[bodyMesh.morphTargetDictionary.mouthFunnel] > 0.55);
    assert.ok(bodyMesh.morphTargetInfluences[bodyMesh.morphTargetDictionary.jawOpen] > 0.45);

    // Switch to 'PP' -> zeroes previous mouthFunnel and sets mouthClose
    applyVisemeToGlb(rigInfo.morphMeshes, 'PP', 0.8, 0.05);
    assert.equal(bodyMesh.morphTargetInfluences[bodyMesh.morphTargetDictionary.mouthFunnel], 0);
    assert.ok(bodyMesh.morphTargetInfluences[bodyMesh.morphTargetDictionary.mouthClose] > 0.6);

    // Apply pain_grimace expression -> drives ARKit browDown + eyeSquint
    applyExpressionToGlb(rigInfo.morphMeshes, 'pain_grimace', SUPPORTED_EXPRESSIONS);
    assert.ok(bodyMesh.morphTargetInfluences[bodyMesh.morphTargetDictionary.browDownLeft] > 0.65);
    assert.ok(bodyMesh.morphTargetInfluences[bodyMesh.morphTargetDictionary.eyeSquintRight] > 0.6);
  });

  it('integrates with DigitalHumanController: hides procedural body on GLB bind and restores cleanly on unload', async () => {
    const patient = buildRealisticPatient([], 'black-male');
    const ctrl = patient.controller;
    const { root, bodyMesh } = createMockHumanoidGlb({ prefix: '' });

    assert.equal(patient.proceduralBodyRoot.visible, true);

    const loaded = await ctrl.loadPatientAppearance('respiratory-severe-001', {
      glbUrl: 'blob:local-patient-test.glb',
      gltfObject: { scene: root, animations: [] },
    });

    assert.equal(loaded.isRiggedGlbAsset, true);
    assert.equal(loaded.renderMode, 'rigged_glb_asset');
    assert.equal(loaded.glbCapabilities.hasHumanoidRig, true);
    assert.equal(loaded.glbCapabilities.hasArkitMorphs, true);
    assert.equal(patient.proceduralBodyRoot.visible, false);

    // Live lip-sync frame drives ARKit blendshapes cleanly
    ctrl.applyLipSyncFrame({ isSpeaking: true, viseme: 'O', weight: 0.85, amplitude: 0.85 });
    assert.ok(bodyMesh.morphTargetInfluences[bodyMesh.morphTargetDictionary.mouthFunnel] > 0.5);

    // Frame update animates breathing & blinking without error
    ctrl.update(0.016, 1.25);

    // Unload restores procedural body cleanly and reports truthful procedural mode
    ctrl.unloadGlbAsset();
    assert.equal(ctrl.isRiggedGlbAsset, false);
    assert.equal(ctrl.renderMode, 'procedural_anatomical_rig');
    assert.equal(patient.proceduralBodyRoot.visible, true);
  });
});
