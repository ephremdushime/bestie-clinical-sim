import * as THREE from 'three';

// ============================================================================
// BESTIE VIRTUAL TEACHING HOSPITAL — PHOTOREALISTIC HUMANOID GLB RETARGETER
// Auto-detects humanoid skeletons and Apple ARKit 52 / Oculus 15 blendshapes
// exported from Avaturn, MetaPerson / Avatar SDK, Blender MPFB2 / Rigify,
// Mixamo, or VRM-converted `.glb` files.
//
// Uses parent-world-space quaternion conjugation and direction-vector aiming
// so retargeting works identically across Avaturn, Mixamo, MetaPerson, VRM,
// and Blender rigs regardless of each exporter's local bone axes or T/A-pose!
// ============================================================================

const BONE_PATTERNS = Object.freeze({
  hips: [/(?:^|[:_.\-]|mixamorig)(hips|pelvis|j_bip_c_hips|root_hips)$/i, /hips|pelvis/i],
  spine: [/(?:^|[:_.\-]|mixamorig)(spine|spine0|j_bip_c_spine)$/i],
  spine1: [/(?:^|[:_.\-]|mixamorig)(spine1|spine_01|spine\.001|chest|j_bip_c_chest)$/i],
  spine2: [/(?:^|[:_.\-]|mixamorig)(spine2|spine_02|spine\.002|upperchest|upper_chest|j_bip_c_upperchest)$/i],
  neck: [/(?:^|[:_.\-]|mixamorig)(neck|neck_01|j_bip_c_neck)$/i],
  head: [/(?:^|[:_.\-]|mixamorig)(head|j_bip_c_head)$/i],
  leftEye: [/(?:^|[:_.\-]|mixamorig)(lefteye|eye_l|eye\.l|j_adj_l_faceeye)$/i],
  rightEye: [/(?:^|[:_.\-]|mixamorig)(righteye|eye_r|eye\.r|j_adj_r_faceeye)$/i],
  leftShoulder: [/(?:^|[:_.\-]|mixamorig)(leftshoulder|clavicle_l|shoulder\.l|j_bip_l_shoulder)$/i],
  rightShoulder: [/(?:^|[:_.\-]|mixamorig)(rightshoulder|clavicle_r|shoulder\.r|j_bip_r_shoulder)$/i],
  leftArm: [/(?:^|[:_.\-]|mixamorig)(leftarm|leftupperarm|upperarm_l|upper_arm\.l|j_bip_l_upperarm)$/i],
  rightArm: [/(?:^|[:_.\-]|mixamorig)(rightarm|rightupperarm|upperarm_r|upper_arm\.r|j_bip_r_upperarm)$/i],
  leftForeArm: [/(?:^|[:_.\-]|mixamorig)(leftforearm|leftlowerarm|lowerarm_l|forearm\.l|j_bip_l_lowerarm)$/i],
  rightForeArm: [/(?:^|[:_.\-]|mixamorig)(rightforearm|rightlowerarm|lowerarm_r|forearm\.r|j_bip_r_lowerarm)$/i],
  leftHand: [/(?:^|[:_.\-]|mixamorig)(lefthand|hand_l|hand\.l|j_bip_l_hand)$/i],
  rightHand: [/(?:^|[:_.\-]|mixamorig)(righthand|hand_r|hand\.r|j_bip_r_hand)$/i],
  leftUpLeg: [/(?:^|[:_.\-]|mixamorig)(leftupleg|leftupperleg|thigh_l|thigh\.l|j_bip_l_upperleg)$/i],
  rightUpLeg: [/(?:^|[:_.\-]|mixamorig)(rightupleg|rightupperleg|thigh_r|thigh\.r|j_bip_r_upperleg)$/i],
  leftLeg: [/(?:^|[:_.\-]|mixamorig)(leftleg|leftlowerleg|calf_l|shin\.l|j_bip_l_lowerleg)$/i],
  rightLeg: [/(?:^|[:_.\-]|mixamorig)(rightleg|rightlowerleg|calf_r|shin\.r|j_bip_r_lowerleg)$/i],
  leftFoot: [/(?:^|[:_.\-]|mixamorig)(leftfoot|foot_l|foot\.l|j_bip_l_foot)$/i],
  rightFoot: [/(?:^|[:_.\-]|mixamorig)(rightfoot|foot_r|foot\.r|j_bip_r_foot)$/i],
});

/**
 * Maps BVIE / Oculus 15 canonical visemes onto Apple ARKit 52 blendshape weights
 * so Avaturn, MetaPerson, and Blender FaceIt/MPFB2 avatars lip-sync accurately
 * with ElevenLabs audio alignment even when `viseme_*` morphs are absent.
 */
export const ARKIT_VISEME_MAP = Object.freeze({
  sil: {},
  aa: { jawOpen: 0.72, mouthLowerDownLeft: 0.25, mouthLowerDownRight: 0.25 },
  E: { jawOpen: 0.42, mouthStretchLeft: 0.48, mouthStretchRight: 0.48, mouthSmileLeft: 0.22, mouthSmileRight: 0.22 },
  I: { jawOpen: 0.24, mouthStretchLeft: 0.62, mouthStretchRight: 0.62, mouthSmileLeft: 0.35, mouthSmileRight: 0.35 },
  O: { jawOpen: 0.56, mouthFunnel: 0.68, mouthPucker: 0.34 },
  U: { jawOpen: 0.30, mouthPucker: 0.76, mouthFunnel: 0.44 },
  PP: { jawOpen: 0.04, mouthClose: 0.85, mouthPressLeft: 0.45, mouthPressRight: 0.45 },
  FF: { jawOpen: 0.14, mouthRollLower: 0.62, mouthUpperUpLeft: 0.28, mouthUpperUpRight: 0.28 },
  TH: { jawOpen: 0.22, mouthLowerDownLeft: 0.28, mouthLowerDownRight: 0.28, tongueOut: 0.22 },
  DD: { jawOpen: 0.24, mouthUpperUpLeft: 0.16, mouthUpperUpRight: 0.16 },
  kk: { jawOpen: 0.30, mouthStretchLeft: 0.18, mouthStretchRight: 0.18 },
  CH: { jawOpen: 0.24, mouthFunnel: 0.56, mouthShrugUpper: 0.25 },
  SS: { jawOpen: 0.14, mouthStretchLeft: 0.44, mouthStretchRight: 0.44, mouthClose: 0.15 },
  nn: { jawOpen: 0.20, mouthClose: 0.22 },
  RR: { jawOpen: 0.28, mouthFunnel: 0.46, mouthPucker: 0.26 },
});

export const ARKIT_VISEME_TARGETS = Object.freeze(
  Array.from(
    new Set(
      Object.values(ARKIT_VISEME_MAP).flatMap((weights) => Object.keys(weights))
    )
  )
);

/**
 * Maps Bestie clinical expressions onto realistic Apple ARKit 52 blendshapes.
 */
export const ARKIT_EXPRESSION_MAP = Object.freeze({
  neutral: {},
  pain_grimace: {
    browDownLeft: 0.55,
    browDownRight: 0.55,
    browInnerUp: 0.34,
    eyeSquintLeft: 0.45,
    eyeSquintRight: 0.45,
    noseSneerLeft: 0.28,
    noseSneerRight: 0.28,
    mouthFrownLeft: 0.36,
    mouthFrownRight: 0.36,
    mouthStretchLeft: 0.20,
    mouthStretchRight: 0.20,
    jawOpen: 0.12,
  },
  dyspnoeic_gasp: {
    browInnerUp: 0.42,
    browOuterUpLeft: 0.14,
    browOuterUpRight: 0.14,
    eyeWideLeft: 0.12,
    eyeWideRight: 0.12,
    jawOpen: 0.20,
    mouthFunnel: 0.14,
    noseSneerLeft: 0.12,
    noseSneerRight: 0.12,
  },
  anxious_frown: {
    browInnerUp: 0.46,
    browDownLeft: 0.24,
    browDownRight: 0.24,
    mouthFrownLeft: 0.28,
    mouthFrownRight: 0.28,
    eyeWideLeft: 0.10,
    eyeWideRight: 0.10,
  },
  fatigued_droop: {
    eyeBlinkLeft: 0.38,
    eyeBlinkRight: 0.38,
    browInnerUp: 0.18,
    mouthFrownLeft: 0.18,
    mouthFrownRight: 0.18,
    jawOpen: 0.06,
  },
  confused_gaze: {
    browDownLeft: 0.40,
    browOuterUpRight: 0.35,
    eyeSquintLeft: 0.22,
    mouthFrownLeft: 0.16,
    mouthFrownRight: 0.16,
  },
  relieved_calm: {
    mouthSmileLeft: 0.30,
    mouthSmileRight: 0.30,
    cheekSquintLeft: 0.16,
    cheekSquintRight: 0.16,
  },
});

export const ARKIT_EXPRESSION_TARGETS = Object.freeze(
  Array.from(
    new Set(
      Object.values(ARKIT_EXPRESSION_MAP).flatMap((weights) => Object.keys(weights))
    )
  )
);

// Bed posture presets defined in patient.group coordinates (+Y up, +Z toward foot of bed, -Z toward pillow/headboard)
const BED_POSTURE_PRESETS = Object.freeze({
  semi_recumbent: {
    torsoTiltX: -0.55,    // 31.5 deg back flush against Fowler backrest
    neckForwardX: 0.24,   // Chin gently forward to meet bedside clinician's gaze
    headAnchor: [0, 0.72, -0.075],
    hipsAnchor: [0, 0.14, 0.30],
    thighDir: [0.06, -0.14, 0.99],
    calfDir: [0.04, -0.18, 0.98],
    upperArmDir: [0.20, -0.82, 0.52],
    foreArmDir: [0.04, -0.26, 0.96],
  },
  sitting_upright: {
    torsoTiltX: -0.18,
    neckForwardX: 0.10,
    headAnchor: [0, 0.79, 0.08],
    hipsAnchor: [0, 0.14, 0.30],
    thighDir: [0.06, -0.14, 0.99],
    calfDir: [0.04, -0.18, 0.98],
    upperArmDir: [0.22, -0.84, 0.46],
    foreArmDir: [0.02, -0.22, 0.97],
  },
  leaning_forward: {
    torsoTiltX: 0.08,
    neckForwardX: -0.06,
    headAnchor: [0, 0.78, 0.22],
    hipsAnchor: [0, 0.14, 0.28],
    thighDir: [0.06, -0.14, 0.99],
    calfDir: [0.04, -0.18, 0.98],
    upperArmDir: [0.20, -0.78, 0.58],
    foreArmDir: [-0.08, -0.26, 0.96],
  },
  supine_flat: {
    torsoTiltX: -1.42,
    neckForwardX: 0.18,
    headAnchor: [0, 0.26, -0.26],
    hipsAnchor: [0, 0.12, 0.32],
    thighDir: [0.04, -0.06, 1.0],
    calfDir: [0.03, -0.08, 1.0],
    upperArmDir: [0.18, -0.12, 0.97],
    foreArmDir: [0.06, -0.06, 1.0],
  },
  guarded_flexed: {
    torsoTiltX: -0.34,
    neckForwardX: 0.20,
    headAnchor: [0, 0.75, 0.02],
    hipsAnchor: [0, 0.14, 0.30],
    thighDir: [0.06, 0.26, 0.96],
    calfDir: [0.04, -0.38, 0.92],
    upperArmDir: [0.14, -0.74, 0.65],
    foreArmDir: [-0.36, -0.16, 0.92],
  },
});

/**
 * Inspects any Three.js Object3D loaded from a `.glb`/`.gltf` file, cataloging
 * humanoid bones, blendshape dictionaries, and rest quaternions.
 */
export function inspectHumanoidGlb(root) {
  const bones = {};
  const morphMeshes = [];
  const availableMorphs = new Set();
  const restBoneQuaternions = {};
  let hasSkinnedMesh = false;

  if (!root || typeof root.traverse !== 'function') {
    return {
      bones,
      morphMeshes,
      availableMorphs,
      restBoneQuaternions,
      hasSkinnedMesh,
      hasHumanoidRig: false,
      hasArkitMorphs: false,
      hasOculusVisemes: false,
      hasCustomClinicalMorphs: false,
    };
  }

  const allBoneNodes = [];
  root.traverse((node) => {
    if (node.isSkinnedMesh) hasSkinnedMesh = true;
    if (node.isBone || node.type === 'Bone') {
      allBoneNodes.push(node);
    }
    if (node.morphTargetDictionary && node.morphTargetInfluences) {
      morphMeshes.push(node);
      for (const name of Object.keys(node.morphTargetDictionary)) {
        availableMorphs.add(name);
      }
    }
  });

  // Match canonical humanoid bones by pattern priority
  for (const [slot, patterns] of Object.entries(BONE_PATTERNS)) {
    for (const pattern of patterns) {
      const match = allBoneNodes.find((b) => pattern.test(b.name || ''));
      if (match) {
        bones[slot] = match;
        restBoneQuaternions[slot] = match.quaternion.clone();
        break;
      }
    }
  }

  const hasArkitMorphs =
    availableMorphs.has('jawOpen') ||
    availableMorphs.has('mouthFunnel') ||
    availableMorphs.has('eyeBlinkLeft') ||
    availableMorphs.has('browInnerUp');
  const hasOculusVisemes =
    availableMorphs.has('viseme_aa') ||
    availableMorphs.has('viseme_O') ||
    availableMorphs.has('viseme_PP');
  const hasCustomClinicalMorphs =
    availableMorphs.has('expr_pain_grimace') ||
    availableMorphs.has('expr_neutral');

  const hasHumanoidRig = Boolean(bones.hips || bones.spine || bones.head);

  return {
    bones,
    morphMeshes,
    availableMorphs,
    restBoneQuaternions,
    hasSkinnedMesh,
    hasHumanoidRig,
    hasArkitMorphs,
    hasOculusVisemes,
    hasCustomClinicalMorphs,
  };
}

/**
 * Applies a world-space / root-space Euler rotation relative to a bone's rest
 * quaternion using parent-world-space quaternion conjugation so the rotation
 * axis is 100% invariant to Mixamo / Avaturn / Blender local bone axes!
 */
export function applyBoneWorldEuler(root, rigInfo, slot, rx = 0, ry = 0, rz = 0, { fromCurrent = false } = {}) {
  const bone = rigInfo?.bones?.[slot];
  const rest = rigInfo?.restBoneQuaternions?.[slot];
  if (!bone || !rest) return false;

  if (!fromCurrent) {
    bone.quaternion.copy(rest);
  }
  root?.updateMatrixWorld?.(true);

  const rootWorldQ = new THREE.Quaternion();
  if (root?.parent) {
    root.parent.getWorldQuaternion(rootWorldQ);
  }
  const parentWorldQ = new THREE.Quaternion();
  if (bone.parent) {
    bone.parent.getWorldQuaternion(parentWorldQ);
  }

  // Express desired Euler in patient.group (root.parent) frame, converted to world frame
  const targetDeltaInFrame = new THREE.Quaternion().setFromEuler(new THREE.Euler(rx, ry, rz, 'XYZ'));
  const worldDeltaQ = rootWorldQ.clone().multiply(targetDeltaInFrame).multiply(rootWorldQ.clone().invert());

  // Conjugate into bone.parent's local space: localDelta = inv(parentWorldQ) * worldDelta * parentWorldQ
  const localDeltaQ = parentWorldQ.clone().invert().multiply(worldDeltaQ).multiply(parentWorldQ);
  bone.quaternion.premultiply(localDeltaQ);
  bone.updateMatrixWorld?.(true);
  return true;
}

/**
 * Backwards-compatible helper used by live gaze/breathing micro-animation loops
 * (applies small root-frame rotation cleanly relative to captured rest/posed quaternion).
 */
export function applyBoneOffsetEuler(rigInfo, slot, rx = 0, ry = 0, rz = 0) {
  const bone = rigInfo?.bones?.[slot];
  const baseQ = rigInfo?.posedBoneQuaternions?.[slot] || rigInfo?.restBoneQuaternions?.[slot];
  if (!bone || !baseQ) return;

  bone.quaternion.copy(baseQ);
  const parentWorldQ = new THREE.Quaternion();
  if (bone.parent) {
    bone.parent.getWorldQuaternion(parentWorldQ);
  }
  const deltaQ = new THREE.Quaternion().setFromEuler(new THREE.Euler(rx, ry, rz, 'XYZ'));
  const localDeltaQ = parentWorldQ.clone().invert().multiply(deltaQ).multiply(parentWorldQ);
  bone.quaternion.premultiply(localDeltaQ);
}

/**
 * Aims a limb bone so the vector from `bone` -> `childBone` aligns cleanly with
 * `targetDirInParentFrame` (expressed in `root.parent` space, e.g. patient.group).
 * Automatically adapts to T-pose, A-pose, or relaxed rest poses!
 */
function aimBoneTowardDirection(root, bone, childBone, targetDirInParentFrame) {
  if (!bone || !childBone) return false;
  root.updateMatrixWorld(true);

  const startW = new THREE.Vector3();
  const endW = new THREE.Vector3();
  bone.getWorldPosition(startW);
  childBone.getWorldPosition(endW);

  const curDirW = endW.sub(startW);
  if (curDirW.lengthSq() < 1e-6) return false;
  curDirW.normalize();

  const parentFrameQ = new THREE.Quaternion();
  if (root.parent) {
    root.parent.getWorldQuaternion(parentFrameQ);
  }
  const targetDirW = targetDirInParentFrame.clone().normalize().applyQuaternion(parentFrameQ);

  const worldDeltaQ = new THREE.Quaternion().setFromUnitVectors(curDirW, targetDirW);
  const parentWorldQ = new THREE.Quaternion();
  if (bone.parent) {
    bone.parent.getWorldQuaternion(parentWorldQ);
  }
  const localDeltaQ = parentWorldQ.clone().invert().multiply(worldDeltaQ).multiply(parentWorldQ);
  bone.quaternion.premultiply(localDeltaQ);
  bone.updateMatrixWorld(true);
  return true;
}

/**
 * Normalizes a rigged humanoid GLB to realistic adult/pediatric stature and
 * retargets its T-pose / A-pose skeleton into a natural hospital bed posture
 * with hips resting on the mattress, legs extending horizontally under the sheet,
 * arms relaxed beside the torso, and head cradled directly on the pillow!
 */
export function fitAndPoseHumanoidOnBed(root, rigInfo, {
  posture = 'semi_recumbent',
  targetHeight = 1.68,
  bodyScale = null,
} = {}) {
  if (!root) return { scaleFactor: 1, posedBones: 0 };

  // 1. Reset all detected bones to their captured rest quaternions & clear root transform
  if (rigInfo?.bones && rigInfo?.restBoneQuaternions) {
    for (const [slot, bone] of Object.entries(rigInfo.bones)) {
      const rest = rigInfo.restBoneQuaternions[slot];
      if (bone && rest) bone.quaternion.copy(rest);
    }
  }
  root.position.set(0, 0, 0);
  root.rotation.set(0, 0, 0);
  root.scale.set(1, 1, 1);
  root.updateMatrixWorld?.(true);

  // 2. Measure true standing height & normalize uniform scale
  let scaleFactor = 1.0;
  try {
    const box = new THREE.Box3().setFromObject(root);
    const size = new THREE.Vector3();
    box.getSize(size);
    if (Number.isFinite(size.y) && size.y > 0.25 && size.y < 10) {
      scaleFactor = targetHeight / size.y;
    }
  } catch {
    scaleFactor = 1.0;
  }

  const sx = bodyScale?.x ?? 1.0;
  const sy = bodyScale?.y ?? 1.0;
  const sz = bodyScale?.z ?? 1.0;
  root.scale.set(scaleFactor * sx, scaleFactor * sy, scaleFactor * sz);
  root.updateMatrixWorld?.(true);

  const preset = BED_POSTURE_PRESETS[posture] || BED_POSTURE_PRESETS.semi_recumbent;
  let posedBones = 0;

  if (rigInfo?.hasHumanoidRig) {
    // 3. Recline entire avatar torso onto Fowler backrest angle around world +X
    root.rotation.set(preset.torsoTiltX, 0, 0);
    root.updateMatrixWorld(true);

    // 4. Aim thighs horizontally forward along mattress (+Z) and calves smoothly under bed sheet
    const { leftUpLeg, rightUpLeg, leftLeg, rightLeg, leftFoot, rightFoot } = rigInfo.bones;
    const thighTargetL = new THREE.Vector3(preset.thighDir[0], preset.thighDir[1], preset.thighDir[2]);
    const thighTargetR = new THREE.Vector3(-preset.thighDir[0], preset.thighDir[1], preset.thighDir[2]);
    const calfTargetL = new THREE.Vector3(preset.calfDir[0], preset.calfDir[1], preset.calfDir[2]);
    const calfTargetR = new THREE.Vector3(-preset.calfDir[0], preset.calfDir[1], preset.calfDir[2]);

    if (leftUpLeg && leftLeg && aimBoneTowardDirection(root, leftUpLeg, leftLeg, thighTargetL)) {
      posedBones++;
    } else if (leftUpLeg && applyBoneWorldEuler(root, rigInfo, 'leftUpLeg', -Math.PI / 2 - preset.torsoTiltX, 0, 0)) {
      posedBones++;
    }
    if (rightUpLeg && rightLeg && aimBoneTowardDirection(root, rightUpLeg, rightLeg, thighTargetR)) {
      posedBones++;
    } else if (rightUpLeg && applyBoneWorldEuler(root, rigInfo, 'rightUpLeg', -Math.PI / 2 - preset.torsoTiltX, 0, 0)) {
      posedBones++;
    }

    if (leftLeg && leftFoot && aimBoneTowardDirection(root, leftLeg, leftFoot, calfTargetL)) {
      posedBones++;
    } else if (leftLeg && applyBoneWorldEuler(root, rigInfo, 'leftLeg', 0.12, 0, 0)) {
      posedBones++;
    }
    if (rightLeg && rightFoot && aimBoneTowardDirection(root, rightLeg, rightFoot, calfTargetR)) {
      posedBones++;
    } else if (rightLeg && applyBoneWorldEuler(root, rigInfo, 'rightLeg', 0.12, 0, 0)) {
      posedBones++;
    }

    // 5. Gently flex cervical neck forward so eyes naturally meet the bedside clinician
    if (rigInfo.bones.neck && applyBoneWorldEuler(root, rigInfo, 'neck', preset.neckForwardX, 0, 0)) {
      posedBones++;
    }

    // 6. Aim upper arms & forearms naturally down beside torso onto the hospital bed
    // (+X is patient's anatomical left when facing +Z!)
    const { leftArm, rightArm, leftForeArm, rightForeArm, leftHand, rightHand } = rigInfo.bones;
    const uArmL = new THREE.Vector3(preset.upperArmDir[0], preset.upperArmDir[1], preset.upperArmDir[2]);
    const uArmR = new THREE.Vector3(-preset.upperArmDir[0], preset.upperArmDir[1], preset.upperArmDir[2]);
    const fArmL = new THREE.Vector3(preset.foreArmDir[0], preset.foreArmDir[1], preset.foreArmDir[2]);
    const fArmR = new THREE.Vector3(-preset.foreArmDir[0], preset.foreArmDir[1], preset.foreArmDir[2]);

    if (leftArm && leftForeArm && aimBoneTowardDirection(root, leftArm, leftForeArm, uArmL)) {
      posedBones++;
    } else if (leftArm && applyBoneWorldEuler(root, rigInfo, 'leftArm', 0.2, 0, -1.15)) {
      posedBones++;
    }
    if (rightArm && rightForeArm && aimBoneTowardDirection(root, rightArm, rightForeArm, uArmR)) {
      posedBones++;
    } else if (rightArm && applyBoneWorldEuler(root, rigInfo, 'rightArm', 0.2, 0, 1.15)) {
      posedBones++;
    }

    if (leftForeArm && leftHand && aimBoneTowardDirection(root, leftForeArm, leftHand, fArmL)) {
      posedBones++;
    } else if (leftForeArm && applyBoneWorldEuler(root, rigInfo, 'leftForeArm', -0.25, 0, 0)) {
      posedBones++;
    }
    if (rightForeArm && rightHand && aimBoneTowardDirection(root, rightForeArm, rightHand, fArmR)) {
      posedBones++;
    } else if (rightForeArm && applyBoneWorldEuler(root, rigInfo, 'rightForeArm', -0.25, 0, 0)) {
      posedBones++;
    }

    // 7. Capture posed baseline quaternions so live breathing/gaze animate AROUND the bed posture!
    rigInfo.posedBoneQuaternions = {};
    for (const [slot, bone] of Object.entries(rigInfo.bones)) {
      if (bone) {
        rigInfo.posedBoneQuaternions[slot] = bone.quaternion.clone();
      }
    }

    // 8. Anchor the POSED skeleton directly onto the bed pillow & mattress!
    // Measuring the actual posed bone position eliminates any feet-vs-hips origin offset.
    root.updateMatrixWorld(true);
    const anchorBone = rigInfo.bones.head || rigInfo.bones.hips;
    const anchorTarget = rigInfo.bones.head
      ? new THREE.Vector3(preset.headAnchor[0], preset.headAnchor[1], preset.headAnchor[2])
      : new THREE.Vector3(preset.hipsAnchor[0], preset.hipsAnchor[1], preset.hipsAnchor[2]);

    if (anchorBone) {
      const actualWorld = new THREE.Vector3();
      anchorBone.getWorldPosition(actualWorld);
      const actualInParent = root.parent
        ? root.parent.worldToLocal(actualWorld.clone())
        : actualWorld.clone();

      root.position.add(anchorTarget.clone().sub(actualInParent));
      root.updateMatrixWorld(true);
    } else {
      root.position.set(0, -0.55, 0.35);
    }
  } else {
    // Non-skeletal static or head-only GLB mesh: seat cleanly on bed pillow/torso frame
    root.position.set(0, 0.05, 0.12);
  }

  return { scaleFactor, posedBones, posture };
}

/**
 * Fits and poses a standing rigged humanoid GLB for clinical staff (Nurse, Student, Consultant),
 * grounding feet at y = 0 and relaxing T-pose/A-pose arms cleanly to natural standing posture.
 */
export function fitAndPoseStandingStaff(root, rigInfo, { targetHeight = 1.72 } = {}) {
  if (!root) return { scaleFactor: 1, posedBones: 0 };

  if (rigInfo?.bones && rigInfo?.restBoneQuaternions) {
    for (const [slot, bone] of Object.entries(rigInfo.bones)) {
      const rest = rigInfo.restBoneQuaternions[slot];
      if (bone && rest) bone.quaternion.copy(rest);
    }
  }
  root.position.set(0, 0, 0);
  root.rotation.set(0, 0, 0);
  root.scale.set(1, 1, 1);
  root.updateMatrixWorld?.(true);

  let scaleFactor = 1.0;
  let minY = 0;
  try {
    const box = new THREE.Box3().setFromObject(root);
    const size = new THREE.Vector3();
    box.getSize(size);
    if (Number.isFinite(size.y) && size.y > 0.25 && size.y < 10) {
      scaleFactor = targetHeight / size.y;
      minY = box.min.y * scaleFactor;
    }
  } catch {
    scaleFactor = 1.0;
  }

  root.scale.setScalar(scaleFactor);
  root.position.y = -minY;
  root.updateMatrixWorld?.(true);

  let posedBones = 0;
  if (rigInfo?.hasHumanoidRig) {
    const { leftArm, rightArm, leftForeArm, rightForeArm, leftHand, rightHand } = rigInfo.bones;
    if (leftArm && leftForeArm && aimBoneTowardDirection(root, leftArm, leftForeArm, new THREE.Vector3(0.14, -0.98, 0.08))) {
      posedBones++;
    } else if (leftArm && applyBoneWorldEuler(root, rigInfo, 'leftArm', 0.06, 0, -1.2)) {
      posedBones++;
    }
    if (rightArm && rightForeArm && aimBoneTowardDirection(root, rightArm, rightForeArm, new THREE.Vector3(-0.14, -0.98, 0.08))) {
      posedBones++;
    } else if (rightArm && applyBoneWorldEuler(root, rigInfo, 'rightArm', 0.06, 0, 1.2)) {
      posedBones++;
    }
    if (leftForeArm && leftHand && aimBoneTowardDirection(root, leftForeArm, leftHand, new THREE.Vector3(0.06, -0.95, 0.30))) {
      posedBones++;
    } else if (leftForeArm && applyBoneWorldEuler(root, rigInfo, 'leftForeArm', -0.18, 0, 0)) {
      posedBones++;
    }
    if (rightForeArm && rightHand && aimBoneTowardDirection(root, rightForeArm, rightHand, new THREE.Vector3(-0.06, -0.95, 0.30))) {
      posedBones++;
    } else if (rightForeArm && applyBoneWorldEuler(root, rigInfo, 'rightForeArm', -0.18, 0, 0)) {
      posedBones++;
    }

    rigInfo.posedBoneQuaternions = {};
    for (const [slot, bone] of Object.entries(rigInfo.bones)) {
      if (bone) rigInfo.posedBoneQuaternions[slot] = bone.quaternion.clone();
    }
  }

  return { scaleFactor, posedBones };
}

/**
 * Applies morph target weights across all morph-capable meshes of a loaded GLB.
 */
export function setGlbMorphWeight(morphMeshes, name, value) {
  if (!Array.isArray(morphMeshes) || morphMeshes.length === 0) return false;
  const clamped = Math.min(1.0, Math.max(0.0, Number(value) || 0));
  let matched = false;
  for (const mesh of morphMeshes) {
    const idx = mesh?.morphTargetDictionary?.[name];
    if (typeof idx === 'number' && mesh.morphTargetInfluences) {
      mesh.morphTargetInfluences[idx] = clamped;
      matched = true;
    }
  }
  return matched;
}

/**
 * Applies a canonical BVIE viseme to BOTH Oculus (`viseme_*`) AND Apple ARKit 52
 * morph targets, decaying unused ARKit mouth shapes cleanly.
 */
export function applyVisemeToGlb(morphMeshes, viseme = 'sil', weight = 0.0, jawScaleFallback = 0.0) {
  if (!Array.isArray(morphMeshes) || morphMeshes.length === 0) return;
  const w = Math.min(1.0, Math.max(0.0, Number(weight) || 0));

  for (const targetName of ARKIT_VISEME_TARGETS) {
    setGlbMorphWeight(morphMeshes, targetName, 0.0);
  }

  if (viseme !== 'sil' && w > 0.005) {
    setGlbMorphWeight(morphMeshes, `viseme_${viseme}`, w);
    const arkitWeights = ARKIT_VISEME_MAP[viseme];
    if (arkitWeights) {
      for (const [morphName, baseWeight] of Object.entries(arkitWeights)) {
        setGlbMorphWeight(morphMeshes, morphName, baseWeight * w);
      }
    }
    if (jawScaleFallback > 0) {
      const targetJaw = arkitWeights?.jawOpen ? Math.max(arkitWeights.jawOpen * w, jawScaleFallback) : jawScaleFallback;
      setGlbMorphWeight(morphMeshes, 'jawOpen', targetJaw);
    }
  }
}

/**
 * Applies a clinical expression to BOTH custom `expr_*` morphs AND ARKit 52 blendshapes.
 */
export function applyExpressionToGlb(morphMeshes, expression = 'neutral', supportedExpressions = []) {
  if (!Array.isArray(morphMeshes) || morphMeshes.length === 0) return;

  for (const key of supportedExpressions) {
    setGlbMorphWeight(morphMeshes, `expr_${key}`, key === expression ? 1.0 : 0.0);
  }
  for (const targetName of ARKIT_EXPRESSION_TARGETS) {
    setGlbMorphWeight(morphMeshes, targetName, 0.0);
  }
  const arkitWeights = ARKIT_EXPRESSION_MAP[expression];
  if (arkitWeights) {
    for (const [morphName, weight] of Object.entries(arkitWeights)) {
      setGlbMorphWeight(morphMeshes, morphName, weight);
    }
  }
}
