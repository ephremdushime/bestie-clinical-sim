import * as THREE from 'three';

// ============================================================================
// BESTIE VIRTUAL TEACHING HOSPITAL — PHOTOREALISTIC HUMANOID GLB RETARGETER
// Auto-detects humanoid skeletons and Apple ARKit 52 / Oculus 15 blendshapes
// exported from Avaturn, MetaPerson / Avatar SDK, Blender MPFB2 / Rigify,
// Mixamo, or VRM-converted `.glb` files.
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
  leftUpLeg: [/(?:^|[:_.\-]|mixamorig)(leftupleg|leftupperleg|thigh_l|thigh\.l|j_bip_l_upperleg)$/i],
  rightUpLeg: [/(?:^|[:_.\-]|mixamorig)(rightupleg|rightupperleg|thigh_r|thigh\.r|j_bip_r_upperleg)$/i],
  leftLeg: [/(?:^|[:_.\-]|mixamorig)(leftleg|leftlowerleg|calf_l|shin\.l|j_bip_l_lowerleg)$/i],
  rightLeg: [/(?:^|[:_.\-]|mixamorig)(rightleg|rightlowerleg|calf_r|shin\.r|j_bip_r_lowerleg)$/i],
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
    browDownLeft: 0.72,
    browDownRight: 0.72,
    browInnerUp: 0.42,
    eyeSquintLeft: 0.68,
    eyeSquintRight: 0.68,
    noseSneerLeft: 0.45,
    noseSneerRight: 0.45,
    mouthFrownLeft: 0.48,
    mouthFrownRight: 0.48,
    mouthStretchLeft: 0.32,
    mouthStretchRight: 0.32,
    jawOpen: 0.24,
  },
  dyspnoeic_gasp: {
    browInnerUp: 0.65,
    browOuterUpLeft: 0.25,
    browOuterUpRight: 0.25,
    eyeWideLeft: 0.38,
    eyeWideRight: 0.38,
    jawOpen: 0.46,
    mouthFunnel: 0.32,
    noseSneerLeft: 0.22,
    noseSneerRight: 0.22,
  },
  anxious_frown: {
    browInnerUp: 0.60,
    browDownLeft: 0.32,
    browDownRight: 0.32,
    mouthFrownLeft: 0.38,
    mouthFrownRight: 0.38,
    eyeWideLeft: 0.18,
    eyeWideRight: 0.18,
  },
  fatigued_droop: {
    eyeBlinkLeft: 0.42,
    eyeBlinkRight: 0.42,
    browInnerUp: 0.22,
    mouthFrownLeft: 0.24,
    mouthFrownRight: 0.24,
    jawOpen: 0.10,
  },
  confused_gaze: {
    browDownLeft: 0.50,
    browOuterUpRight: 0.45,
    eyeSquintLeft: 0.28,
    mouthFrownLeft: 0.20,
    mouthFrownRight: 0.20,
  },
  relieved_calm: {
    mouthSmileLeft: 0.36,
    mouthSmileRight: 0.36,
    cheekSquintLeft: 0.20,
    cheekSquintRight: 0.20,
  },
});

export const ARKIT_EXPRESSION_TARGETS = Object.freeze(
  Array.from(
    new Set(
      Object.values(ARKIT_EXPRESSION_MAP).flatMap((weights) => Object.keys(weights))
    )
  )
);

const BED_POSTURE_EULERS = Object.freeze({
  semi_recumbent: {
    rootTiltX: -0.55,
    hipFlexX: 0.56,
    kneeFlexX: 0.14,
    spinePitchX: 0.04,
    neckPitchX: 0.28,
    armDownZ: 1.18,
    armFwdX: 0.18,
    foreArmFlexX: -0.22,
  },
  sitting_upright: {
    rootTiltX: -0.22,
    hipFlexX: 0.92,
    kneeFlexX: 0.18,
    spinePitchX: 0.08,
    neckPitchX: 0.14,
    armDownZ: 1.14,
    armFwdX: 0.26,
    foreArmFlexX: -0.32,
  },
  leaning_forward: {
    rootTiltX: -0.10,
    hipFlexX: 1.12,
    kneeFlexX: 0.20,
    spinePitchX: 0.18,
    neckPitchX: 0.10,
    armDownZ: 1.10,
    armFwdX: 0.40,
    foreArmFlexX: -0.45,
  },
  supine_flat: {
    rootTiltX: -1.42,
    hipFlexX: 0.04,
    kneeFlexX: 0.05,
    spinePitchX: 0.0,
    neckPitchX: 0.12,
    armDownZ: 1.24,
    armFwdX: 0.06,
    foreArmFlexX: -0.10,
  },
  guarded_flexed: {
    rootTiltX: -0.38,
    hipFlexX: 0.78,
    kneeFlexX: 0.42,
    spinePitchX: 0.14,
    neckPitchX: 0.24,
    armDownZ: 1.05,
    armFwdX: 0.45,
    foreArmFlexX: -0.75,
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
 * Helper to apply an Euler delta relative to a bone's captured rest quaternion
 * so repeated posture/gaze updates never compound or drift.
 */
export function applyBoneOffsetEuler(rigInfo, slot, rx = 0, ry = 0, rz = 0) {
  const bone = rigInfo?.bones?.[slot];
  const rest = rigInfo?.restBoneQuaternions?.[slot];
  if (!bone || !rest) return;
  const deltaQ = new THREE.Quaternion().setFromEuler(new THREE.Euler(rx, ry, rz, 'XYZ'));
  bone.quaternion.copy(rest).multiply(deltaQ);
}

/**
 * Normalizes a rigged humanoid GLB to realistic adult/pediatric stature and
 * retargets its T-pose / A-pose skeleton into a natural hospital bed posture
 * aligned with `patient.group` local space.
 */
export function fitAndPoseHumanoidOnBed(root, rigInfo, {
  posture = 'semi_recumbent',
  targetHeight = 1.68,
  bodyScale = null,
} = {}) {
  if (!root) return { scaleFactor: 1, posedBones: 0 };

  // Reset root transform before measuring natural bounding height
  root.position.set(0, 0, 0);
  root.rotation.set(0, 0, 0);
  root.scale.set(1, 1, 1);
  root.updateMatrixWorld?.(true);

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

  const preset = BED_POSTURE_EULERS[posture] || BED_POSTURE_EULERS.semi_recumbent;
  let posedBones = 0;

  if (rigInfo?.hasHumanoidRig) {
    // Place pelvis comfortably on the mattress top in patient.group local space
    // (torso reclines backward toward headboard -Z, legs extend toward footboard +Z)
    root.position.set(0, 0.16, 0.36);
    root.rotation.set(preset.rootTiltX, 0, 0);

    // Counter-flex hips & slightly bend knees so legs rest naturally along mattress
    if (rigInfo.bones.leftUpLeg) {
      applyBoneOffsetEuler(rigInfo, 'leftUpLeg', -preset.hipFlexX, 0, -0.04);
      posedBones++;
    }
    if (rigInfo.bones.rightUpLeg) {
      applyBoneOffsetEuler(rigInfo, 'rightUpLeg', -preset.hipFlexX, 0, 0.04);
      posedBones++;
    }
    if (rigInfo.bones.leftLeg) {
      applyBoneOffsetEuler(rigInfo, 'leftLeg', preset.kneeFlexX, 0, 0);
      posedBones++;
    }
    if (rigInfo.bones.rightLeg) {
      applyBoneOffsetEuler(rigInfo, 'rightLeg', preset.kneeFlexX, 0, 0);
      posedBones++;
    }

    // Gentle spine & cervical flexion so patient's eyes naturally meet bedside clinician
    if (rigInfo.bones.spine) {
      applyBoneOffsetEuler(rigInfo, 'spine', preset.spinePitchX, 0, 0);
      posedBones++;
    }
    if (rigInfo.bones.spine1) {
      applyBoneOffsetEuler(rigInfo, 'spine1', preset.spinePitchX * 0.8, 0, 0);
      posedBones++;
    }
    if (rigInfo.bones.neck) {
      applyBoneOffsetEuler(rigInfo, 'neck', preset.neckPitchX, 0, 0);
      posedBones++;
    }

    // Relax arms out of T-pose / A-pose down beside torso onto hospital bed
    if (rigInfo.bones.leftArm) {
      applyBoneOffsetEuler(rigInfo, 'leftArm', preset.armFwdX, 0, preset.armDownZ);
      posedBones++;
    }
    if (rigInfo.bones.rightArm) {
      applyBoneOffsetEuler(rigInfo, 'rightArm', preset.armFwdX, 0, -preset.armDownZ);
      posedBones++;
    }
    if (rigInfo.bones.leftForeArm) {
      applyBoneOffsetEuler(rigInfo, 'leftForeArm', preset.foreArmFlexX, 0, 0);
      posedBones++;
    }
    if (rigInfo.bones.rightForeArm) {
      applyBoneOffsetEuler(rigInfo, 'rightForeArm', preset.foreArmFlexX, 0, 0);
      posedBones++;
    }
  } else {
    // Non-skeletal static or head-only GLB mesh: seat cleanly on bed pillow/torso frame
    root.position.set(0, 0.05, 0.12);
  }

  return { scaleFactor, posedBones, posture };
}

/**
 * Fits and poses a standing rigged humanoid GLB for clinical staff (Nurse, Student, Consultant),
 * grounding feet at y = 0 and relaxing T-pose arms to natural standing posture.
 */
export function fitAndPoseStandingStaff(root, rigInfo, { targetHeight = 1.72 } = {}) {
  if (!root) return { scaleFactor: 1, posedBones: 0 };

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

  let posedBones = 0;
  if (rigInfo?.hasHumanoidRig) {
    if (rigInfo.bones.leftArm) {
      applyBoneOffsetEuler(rigInfo, 'leftArm', 0.06, 0, 1.22);
      posedBones++;
    }
    if (rigInfo.bones.rightArm) {
      applyBoneOffsetEuler(rigInfo, 'rightArm', 0.06, 0, -1.22);
      posedBones++;
    }
    if (rigInfo.bones.leftForeArm) {
      applyBoneOffsetEuler(rigInfo, 'leftForeArm', -0.18, 0, 0);
      posedBones++;
    }
    if (rigInfo.bones.rightForeArm) {
      applyBoneOffsetEuler(rigInfo, 'rightForeArm', -0.18, 0, 0);
      posedBones++;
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

  // Clear previous ARKit mouth shapes first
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
    // Preserve explicit jawOpen compatibility when caller passes a direct jaw magnitude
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
