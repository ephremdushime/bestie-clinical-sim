import * as THREE from 'three';
import {
  CONTROLLED_EMOTIONS,
  PATIENT_APPEARANCE_LIBRARY,
  SUPPORTED_BREATHING_PATTERNS,
  SUPPORTED_CLINICAL_REACTIONS,
  SUPPORTED_EXPRESSIONS,
  SUPPORTED_POSTURES,
  resolvePatientProfile,
} from './patientProfiles.js';
import {
  ARKIT_VISEME_TARGETS,
  inspectHumanoidGlb,
  fitAndPoseHumanoidOnBed,
  applyBoneOffsetEuler,
  applyVisemeToGlb,
  applyExpressionToGlb,
  setGlbMorphWeight,
} from './humanRetargeter.js';

// ============================================================================
// BESTIE VIRTUAL TEACHING HOSPITAL — DIGITAL HUMAN CONTROLLER (Phase 2)
// Implements Part IV Section 6.3 Required Controller Contract and Section 8.6
// Deterministic Physiology-to-Animation Synchronization.
//
// Truthful Asset Reporting Policy (Section 6.1):
// Never claims primitive/procedural geometry is a photorealistic scan.
// Explicitly tracks `isRiggedGlbAsset` (`false` when using the procedural
// anatomical rig, `true` only when a rigged GLB/GLTF character is active).
// ============================================================================

const POSTURE_TORSO_TILT = Object.freeze({
  sitting_upright: -0.22,
  leaning_forward: -0.10,
  semi_recumbent: -0.55,
  supine_flat: -1.42,
  guarded_flexed: -0.38,
});

const GAZE_PRESETS = Object.freeze({
  student: { yaw: 0.0, pitch: 0.04, eyesClosed: false },
  monitor: { yaw: 0.42, pitch: 0.12, eyesClosed: false },
  away: { yaw: -0.45, pitch: -0.05, eyesClosed: false },
  down: { yaw: 0.0, pitch: -0.28, eyesClosed: false },
  closed: { yaw: 0.0, pitch: -0.08, eyesClosed: true },
});

const EMOTION_TO_BEHAVIOUR = Object.freeze({
  calm: { expression: 'neutral', gaze: 'student', restlessness: 0.0 },
  anxious: { expression: 'anxious_frown', gaze: 'monitor', restlessness: 0.35 },
  afraid: { expression: 'anxious_frown', gaze: 'student', restlessness: 0.55 },
  irritated: { expression: 'pain_grimace', gaze: 'away', restlessness: 0.40 },
  confused: { expression: 'confused_gaze', gaze: 'away', restlessness: 0.30 },
  in_pain: { expression: 'pain_grimace', gaze: 'down', restlessness: 0.45 },
  distressed: { expression: 'dyspnoeic_gasp', gaze: 'student', restlessness: 0.70 },
  relieved: { expression: 'relieved_calm', gaze: 'student', restlessness: 0.0 },
});

const VISEME_JAW_OPEN = Object.freeze({
  sil: 0.0,
  aa: 0.042,
  E: 0.028,
  I: 0.020,
  O: 0.036,
  U: 0.024,
  PP: 0.004,
  FF: 0.012,
  TH: 0.018,
  DD: 0.016,
  kk: 0.020,
  CH: 0.018,
  SS: 0.012,
  nn: 0.015,
  RR: 0.022,
});

function parseNumericVital(raw, fallback) {
  if (typeof raw === 'number' && Number.isFinite(raw)) return raw;
  if (typeof raw === 'string') {
    const m = raw.match(/-?\d+(\.\d+)?/);
    if (m) return parseFloat(m[0]);
  }
  return fallback;
}

export class DigitalHumanController {
  /**
   * @param {object} patientRig Procedural anatomical rig returned by buildRealisticPatient()
   * @param {object} [options]
   */
  constructor(patientRig = null, options = {}) {
    this.patientRig = patientRig;
    this.assetLoader = options.assetLoader || null;

    const initialId = options.initialAppearanceId || (patientRig?.getPhenotype?.() ?? 'respiratory-severe-001');
    this.currentProfile = resolvePatientProfile(initialId);

    // Truthful rendering telemetry (Section 6.1)
    this.isRiggedGlbAsset = false;
    this.renderMode = 'procedural_anatomical_rig';
    this.activeGlbUrl = null;
    this.gltfScene = null;
    this.glbRigInfo = null;
    this.mixer = null;
    this.animationClips = new Map();
    this.morphTargetMeshes = [];
    this._blinkTimer = 2.6;

    // Canonical controller state
    this.state = {
      appearanceId: this.currentProfile.profileId,
      caseId: this.currentProfile.caseId,
      phenotypeKey: this.currentProfile.phenotypeKey,
      expression: this.currentProfile.baselineExpression || 'neutral',
      emotion: this.currentProfile.baselineEmotion || 'calm',
      gazeTarget: 'student',
      gazeVector: { yaw: 0.0, pitch: 0.04, eyesClosed: false },
      isSpeaking: false,
      currentViseme: 'sil',
      speechAmplitude: 0.0,
      breathingPattern: this.currentProfile.baselineBreathingPattern || 'normal_vesicular',
      respiratoryRate: 18,
      posture: this.currentProfile.baselinePosture || 'semi_recumbent',
      lastClinicalReaction: null,
      reactionExpiryTime: 0,
      restlessness: 0.0,
      cyanosisLevel: 0.0,
      diaphoresisLevel: 0.0,
      pallorLevel: 0.0,
      flushLevel: 0.0,
      icterusLevel: 0.0,
      rigorsActive: false,
      oxygenActive: false,
    };
  }

  /**
   * Section 6.3.1: Load patient appearance profile and optional rigged GLB/GLTF asset.
   * Falls back cleanly to the procedural anatomical rig when no external GLB exists,
   * while maintaining truthful `isRiggedGlbAsset` reporting.
   */
  async loadPatientAppearance(appearanceId, options = {}) {
    const profile = resolvePatientProfile(appearanceId);
    this.currentProfile = profile;
    this.state.appearanceId = profile.profileId;
    this.state.caseId = profile.caseId;
    this.state.phenotypeKey = profile.phenotypeKey;

    // 1. Apply phenotype and body scale to procedural anatomical rig
    if (this.patientRig) {
      this.patientRig.setPhenotype?.(profile.phenotypeKey);
      if (this.patientRig.group && profile.bodyScale) {
        this.patientRig.group.scale.set(
          profile.bodyScale.x ?? 1.0,
          profile.bodyScale.y ?? 1.0,
          profile.bodyScale.z ?? 1.0
        );
      }
      if (profile.pathologyVisual && options.applyBaselinePathology !== false) {
        this.patientRig.setTraumaVisual?.(profile.pathologyVisual);
      }
    }

    // 2. Check if a rigged GLB/GLTF asset or injected mock GLTF is provided
    const glbUrl = options.glbUrl ?? profile.glbAssetUrl ?? null;
    const loader = options.assetLoader ?? this.assetLoader;
    let gltfLoaded = false;

    if (options.gltfObject && options.gltfObject.scene) {
      this._bindGltfAsset(options.gltfObject, glbUrl || 'injected://rigged-patient.glb');
      gltfLoaded = true;
    } else if (glbUrl && typeof loader === 'function') {
      const loaded = await loader(glbUrl, () => null);
      if (loaded && (loaded.isObject3D || loaded.scene)) {
        const gltfObj = loaded.scene ? loaded : { scene: loaded, animations: loaded.animations || [] };
        this._bindGltfAsset(gltfObj, glbUrl);
        gltfLoaded = true;
      }
    }

    if (!gltfLoaded) {
      this.unloadGlbAsset();
    }

    // 3. Apply baseline posture, emotion, expression, and breathing pattern
    this.setPosture(profile.baselinePosture || 'semi_recumbent');
    this.setEmotion(profile.baselineEmotion || 'calm');
    this.setExpression(profile.baselineExpression || 'neutral');
    this.setBreathingPattern(profile.baselineBreathingPattern || 'normal_vesicular');

    return {
      profileId: profile.profileId,
      caseId: profile.caseId,
      fictionalName: profile.fictionalName,
      ageYears: profile.ageYears,
      sex: profile.sex,
      phenotypeKey: profile.phenotypeKey,
      isRiggedGlbAsset: this.isRiggedGlbAsset,
      renderMode: this.renderMode,
      activeGlbUrl: this.activeGlbUrl,
      glbCapabilities: this._getGlbCapabilities(),
      voiceProfile: profile.voiceProfile,
      supportedLanguages: profile.supportedLanguages,
    };
  }

  _getGlbCapabilities() {
    if (!this.isRiggedGlbAsset || !this.glbRigInfo) {
      return null;
    }
    return {
      hasHumanoidRig: Boolean(this.glbRigInfo.hasHumanoidRig),
      hasSkinnedMesh: Boolean(this.glbRigInfo.hasSkinnedMesh),
      hasArkitMorphs: Boolean(this.glbRigInfo.hasArkitMorphs),
      hasOculusVisemes: Boolean(this.glbRigInfo.hasOculusVisemes),
      boneCount: Object.keys(this.glbRigInfo.bones || {}).length,
      morphCount: this.glbRigInfo.availableMorphs?.size || 0,
    };
  }

  /**
   * Detaches any active rigged GLB avatar and cleanly restores the built-in
   * procedural anatomical patient rig.
   */
  unloadGlbAsset() {
    if (this.gltfScene && this.patientRig?.group && this.gltfScene.parent === this.patientRig.group) {
      this.patientRig.group.remove(this.gltfScene);
    }
    this.isRiggedGlbAsset = false;
    this.renderMode = 'procedural_anatomical_rig';
    this.activeGlbUrl = null;
    this.gltfScene = null;
    this.glbRigInfo = null;
    this.mixer = null;
    this.animationClips.clear();
    this.morphTargetMeshes = [];
    this.patientRig?.setProceduralBodyVisible?.(true);
    return { isRiggedGlbAsset: false, renderMode: this.renderMode };
  }

  _bindGltfAsset(gltfObj, sourceUrl) {
    // Detach any prior GLB scene first to avoid overlapping meshes
    if (this.gltfScene && this.patientRig?.group && this.gltfScene.parent === this.patientRig.group) {
      this.patientRig.group.remove(this.gltfScene);
    }

    this.gltfScene = gltfObj.scene;
    this.activeGlbUrl = sourceUrl;
    this.isRiggedGlbAsset = true;
    this.renderMode = 'rigged_glb_asset';
    this.animationClips.clear();

    // Inspect humanoid skeleton + ARKit/Oculus morph target capabilities
    this.glbRigInfo = inspectHumanoidGlb(this.gltfScene);
    this.morphTargetMeshes = this.glbRigInfo.morphMeshes;

    if (this.patientRig?.group && this.gltfScene.isObject3D) {
      this.patientRig.group.add(this.gltfScene);
      // Hide procedural body meshes cleanly while keeping pillow, O2 mask, IV & clinical interactables
      this.patientRig.setProceduralBodyVisible?.(false);
    }

    if (this.glbRigInfo.hasHumanoidRig) {
      fitAndPoseHumanoidOnBed(this.gltfScene, this.glbRigInfo, {
        posture: this.state.posture || this.currentProfile?.baselinePosture || 'semi_recumbent',
        bodyScale: this.currentProfile?.bodyScale || null,
      });
    }

    if (Array.isArray(gltfObj.animations) && gltfObj.animations.length > 0) {
      this.mixer = new THREE.AnimationMixer(this.gltfScene);
      for (const clip of gltfObj.animations) {
        if (clip?.name) {
          this.animationClips.set(clip.name, clip);
        }
      }
    } else {
      this.mixer = null;
    }
  }

  _setMorphTarget(name, value) {
    const clamped = Math.min(1.0, Math.max(0.0, value));
    for (const mesh of this.morphTargetMeshes) {
      const idx = mesh.morphTargetDictionary?.[name];
      if (typeof idx === 'number' && mesh.morphTargetInfluences) {
        mesh.morphTargetInfluences[idx] = clamped;
      }
    }
  }

  /**
   * Section 6.3.2: Set facial expression via morph targets (if GLB loaded)
   * and procedural rig brow/lid/jaw articulation.
   */
  setExpression(expression = 'neutral') {
    const resolved = SUPPORTED_EXPRESSIONS.includes(expression) ? expression : 'neutral';
    this.state.expression = resolved;

    // Drive custom clinical `expr_*` morphs AND Apple ARKit 52 blendshapes
    applyExpressionToGlb(this.morphTargetMeshes, resolved, SUPPORTED_EXPRESSIONS);

    if (this.patientRig) {
      if (resolved === 'pain_grimace') {
        this.patientRig.setExpressionState?.({
          lidSquint: 0.55,
          jawDrop: 0.022,
          browFurrow: 0.85,
        });
      } else if (resolved === 'dyspnoeic_gasp') {
        this.patientRig.setExpressionState?.({
          lidSquint: 0.15,
          jawDrop: 0.032,
          browFurrow: 0.60,
        });
      } else if (resolved === 'anxious_frown') {
        this.patientRig.setExpressionState?.({
          lidSquint: 0.0,
          jawDrop: 0.008,
          browFurrow: 0.50,
        });
      } else if (resolved === 'fatigued_droop') {
        this.patientRig.setExpressionState?.({
          lidSquint: 0.45,
          jawDrop: 0.010,
          browFurrow: 0.20,
        });
      } else if (resolved === 'confused_gaze') {
        this.patientRig.setExpressionState?.({
          lidSquint: 0.25,
          jawDrop: 0.014,
          browFurrow: 0.35,
        });
      } else {
        this.patientRig.setExpressionState?.({
          lidSquint: 0.0,
          jawDrop: 0.0,
          browFurrow: 0.0,
        });
      }
    }
    return this.state.expression;
  }

  /**
   * Section 6.3.3: Direct 3D eyeball gaze and subtle head turn toward a preset or 3D point.
   */
  setGaze(target = 'student') {
    if (typeof target === 'string' && GAZE_PRESETS[target]) {
      this.state.gazeTarget = target;
      this.state.gazeVector = { ...GAZE_PRESETS[target] };
    } else if (target && typeof target === 'object') {
      const yaw = Math.max(-0.75, Math.min(0.75, Number(target.x || 0) * 0.45));
      const pitch = Math.max(-0.45, Math.min(0.45, Number(target.y || 0) * 0.30));
      this.state.gazeTarget = 'custom_coordinates';
      this.state.gazeVector = { yaw, pitch, eyesClosed: Boolean(target.eyesClosed) };
    } else {
      this.state.gazeTarget = 'student';
      this.state.gazeVector = { ...GAZE_PRESETS.student };
    }

    this.patientRig?.setGazeVector?.(this.state.gazeVector);
    const yawPos = Math.max(0, this.state.gazeVector.yaw);
    const yawNeg = Math.max(0, -this.state.gazeVector.yaw);
    const pitchPos = Math.max(0, this.state.gazeVector.pitch);
    const pitchNeg = Math.max(0, -this.state.gazeVector.pitch);
    this._setMorphTarget('eyeLookOutLeft', yawPos);
    this._setMorphTarget('eyeLookInLeft', yawNeg);
    this._setMorphTarget('eyeLookInRight', yawPos);
    this._setMorphTarget('eyeLookOutRight', yawNeg);
    this._setMorphTarget('eyeLookUpLeft', pitchPos);
    this._setMorphTarget('eyeLookUpRight', pitchPos);
    this._setMorphTarget('eyeLookDownLeft', pitchNeg);
    this._setMorphTarget('eyeLookDownRight', pitchNeg);
    if (this.state.gazeVector.eyesClosed) {
      this._setMorphTarget('eyeBlinkLeft', 1.0);
      this._setMorphTarget('eyeBlinkRight', 1.0);
    }
    if (this.isRiggedGlbAsset && this.glbRigInfo?.bones?.head) {
      applyBoneOffsetEuler(
        this.glbRigInfo,
        'head',
        -this.state.gazeVector.pitch * 0.45,
        this.state.gazeVector.yaw * 0.45,
        0
      );
    }
    return { target: this.state.gazeTarget, ...this.state.gazeVector };
  }

  /**
   * Section 6.3.4 & 7.5: Controlled emotional state machine.
   * Coordinates facial expression, gaze direction, and motor restlessness.
   */
  setEmotion(emotion = 'calm') {
    const resolved = CONTROLLED_EMOTIONS.includes(emotion) ? emotion : 'calm';
    this.state.emotion = resolved;
    const behaviour = EMOTION_TO_BEHAVIOUR[resolved] || EMOTION_TO_BEHAVIOUR.calm;
    this.state.restlessness = behaviour.restlessness;
    this.setExpression(behaviour.expression);
    this.setGaze(behaviour.gaze);
    return this.state.emotion;
  }

  /**
   * Section 6.3.5: Synchronized speech animation with jaw articulation and viseme weights.
   */
  setSpeechAnimation(isSpeaking, options = {}) {
    const active = Boolean(isSpeaking);
    this.state.isSpeaking = active;
    const viseme = active ? (options.viseme || 'aa') : 'sil';
    const amplitude = active ? Math.min(1.0, Math.max(0.1, Number(options.amplitude ?? 0.75))) : 0.0;
    this.state.currentViseme = viseme;
    this.state.speechAmplitude = amplitude;

    const jawOpen = active ? (VISEME_JAW_OPEN[viseme] ?? 0.032) * amplitude : 0.0;
    if (!active) {
      for (const key of Object.keys(VISEME_JAW_OPEN)) {
        if (key !== 'sil') this._setMorphTarget(`viseme_${key}`, 0.0);
      }
      applyVisemeToGlb(this.morphTargetMeshes, 'sil', 0.0, 0.0);
    } else {
      applyVisemeToGlb(this.morphTargetMeshes, viseme, amplitude, Math.min(1.0, jawOpen * 20));
    }

    if (this.patientRig) {
      this.patientRig.setTalking?.(active);
      this.patientRig.setVisemeJawDrop?.(jawOpen);
    }

    return {
      isSpeaking: this.state.isSpeaking,
      viseme: this.state.currentViseme,
      amplitude: this.state.speechAmplitude,
      jawOpen,
    };
  }

  /**
   * BVIE WP5: Frame-by-frame audio-synchronized lip-sync articulation.
   * Updates rigged GLB/GLTF viseme morph targets (decaying previous viseme cleanly)
   * AND procedural anatomical rig jaw aperture without falsely claiming photorealism.
   */
  applyLipSyncFrame({ isSpeaking = false, viseme = 'sil', prevViseme = null, weight = 0, amplitude = 0 } = {}) {
    if (!isSpeaking || viseme === 'sil' || weight <= 0.01) {
      return this.resetLipSync();
    }
    if (prevViseme && prevViseme !== viseme && prevViseme !== 'sil') {
      this._setMorphTarget(`viseme_${prevViseme}`, 0.0);
    }
    const clampedWeight = Math.min(1.0, Math.max(0.0, Number(weight)));
    const clampedAmp = Math.min(1.0, Math.max(0.1, Number(amplitude || clampedWeight)));
    this.state.isSpeaking = true;
    this.state.currentViseme = viseme;
    this.state.speechAmplitude = clampedAmp;

    const jawOpen = (VISEME_JAW_OPEN[viseme] ?? 0.028) * clampedWeight;
    applyVisemeToGlb(this.morphTargetMeshes, viseme, clampedWeight, Math.min(1.0, jawOpen * 22));

    if (this.patientRig) {
      this.patientRig.setTalking?.(true);
      this.patientRig.setVisemeJawDrop?.(jawOpen);
    }
    return {
      isSpeaking: true,
      viseme,
      weight: clampedWeight,
      jawOpen,
      renderMode: this.renderMode,
    };
  }

  /**
   * Immediately zero all viseme morph targets and jaw drop on speech end or interruption.
   */
  resetLipSync() {
    this.state.isSpeaking = false;
    this.state.currentViseme = 'sil';
    this.state.speechAmplitude = 0.0;
    for (const key of Object.keys(VISEME_JAW_OPEN)) {
      if (key !== 'sil') this._setMorphTarget(`viseme_${key}`, 0.0);
    }
    for (const arkitTarget of ARKIT_VISEME_TARGETS) {
      this._setMorphTarget(arkitTarget, 0.0);
    }
    this._setMorphTarget('jawOpen', 0.0);
    if (this.patientRig) {
      this.patientRig.setTalking?.(false);
      this.patientRig.setVisemeJawDrop?.(0.0);
    }
    return { isSpeaking: false, viseme: 'sil', weight: 0.0, jawOpen: 0.0, renderMode: this.renderMode };
  }

  /**
   * Section 6.3.6: Configure thoracic and abdominal breathing pattern and rate.
   */
  setBreathingPattern(pattern = 'normal_vesicular', options = {}) {
    const resolved = SUPPORTED_BREATHING_PATTERNS.includes(pattern)
      ? pattern
      : 'normal_vesicular';
    this.state.breathingPattern = resolved;

    const defaultRates = {
      normal_vesicular: 16,
      tachypnoeic_distress: 32,
      kussmaul_deep: 28,
      shallow_guarded: 24,
      laboured_orthopnoeic: 30,
      slow_depressed: 8,
    };

    const rr = typeof options.respiratoryRate === 'number'
      ? options.respiratoryRate
      : (defaultRates[resolved] || 18);
    this.state.respiratoryRate = rr;

    const isDistressed =
      options.distress !== undefined
        ? Boolean(options.distress)
        : (resolved === 'tachypnoeic_distress' || resolved === 'laboured_orthopnoeic' || resolved === 'kussmaul_deep');

    if (this.patientRig) {
      this.patientRig.setBreathing?.(rr);
      this.patientRig.setRespiratoryPatternState?.({
        pattern: resolved,
        respiratoryDistress: isDistressed,
        deepFactor: resolved === 'kussmaul_deep' ? 1.45 : (resolved === 'shallow_guarded' ? 0.65 : 1.0),
      });
    }

    return {
      pattern: this.state.breathingPattern,
      respiratoryRate: this.state.respiratoryRate,
      distress: isDistressed,
    };
  }

  /**
   * Section 6.3.7: Configure patient bed posture and Fowler elevation angle.
   */
  setPosture(posture = 'semi_recumbent') {
    const resolved = SUPPORTED_POSTURES.includes(posture) ? posture : 'semi_recumbent';
    this.state.posture = resolved;
    const tilt = POSTURE_TORSO_TILT[resolved] ?? -0.55;

    if (this.patientRig) {
      if (resolved === 'leaning_forward') {
        this.patientRig.sitForward?.();
      } else if (resolved === 'semi_recumbent') {
        this.patientRig.lieBack?.();
      } else {
        this.patientRig.setTorsoTilt?.(tilt);
      }
    }

    if (this.isRiggedGlbAsset && this.gltfScene && this.glbRigInfo?.hasHumanoidRig) {
      fitAndPoseHumanoidOnBed(this.gltfScene, this.glbRigInfo, {
        posture: resolved,
        bodyScale: this.currentProfile?.bodyScale || null,
      });
    }

    return { posture: this.state.posture, torsoTiltRadians: tilt };
  }

  /**
   * Section 6.3.8: Trigger discrete clinical reaction or examination compliance manoeuvre.
   */
  playClinicalReaction(reaction) {
    const resolved = SUPPORTED_CLINICAL_REACTIONS.includes(reaction)
      ? reaction
      : 'pain_wince';
    this.state.lastClinicalReaction = resolved;
    this.state.reactionExpiryTime = Date.now() + 2500;

    if (this.mixer && this.animationClips.has(resolved)) {
      const action = this.mixer.clipAction(this.animationClips.get(resolved));
      action?.reset?.().play?.();
    }

    if (this.patientRig) {
      switch (resolved) {
        case 'pain_wince':
          this.setExpression('pain_grimace');
          this.patientRig.triggerPainWince?.();
          break;
        case 'cough':
          this.setExpression('dyspnoeic_gasp');
          this.patientRig.triggerCoughBout?.();
          break;
        case 'shiver_rigors':
          this.state.rigorsActive = true;
          this.patientRig.setRigors?.(true);
          break;
        case 'restlessness':
          this.state.restlessness = 0.75;
          this.patientRig.setRestlessness?.(0.75);
          break;
        case 'weakness_slump':
          this.setExpression('fatigued_droop');
          this.setPosture('semi_recumbent');
          break;
        case 'reduced_responsiveness':
          this.setExpression('fatigued_droop');
          this.setGaze('closed');
          break;
        case 'recovery_relief':
          this.state.rigorsActive = false;
          this.patientRig.setRigors?.(false);
          this.setEmotion('relieved');
          break;
        case 'deep_breath':
          this.patientRig.takeDeepBreath?.();
          break;
        case 'open_mouth':
          this.patientRig.openMouth?.();
          break;
        case 'pupillary_constriction':
          this.patientRig.shinePenlight?.();
          break;
        default:
          break;
      }
    }

    return { reaction: resolved, timestamp: Date.now() };
  }

  /**
   * Section 8.6: Deterministically synchronize patient visual signs, breathing,
   * posture, and emotional distress with the authoritative backend physiology state.
   * Ensures patient appearance NEVER contradicts the bedside vital-sign monitor.
   */
  syncFromPhysiologyState(simState = {}, caseContext = {}) {
    if (!simState || typeof simState !== 'object') return this.getTelemetrySnapshot();

    const vitals = simState.vitals || {};
    const done = Array.isArray(simState.done_interventions) ? simState.done_interventions : [];
    const status = String(simState.status || 'unstable').toLowerCase();
    const caseId = simState.case_id || caseContext.caseId || this.state.caseId;

    const hr = parseNumericVital(vitals.hr ?? vitals['Heart rate'] ?? vitals.Pulse, 96);
    const rr = parseNumericVital(vitals.rr ?? vitals['Respiratory rate'], 18);
    const spo2 = parseNumericVital(vitals.spo2 ?? vitals['SpO₂'] ?? vitals['Oxygen saturation'], 96);
    const temp = parseNumericVital(vitals.temp ?? vitals.Temperature, 37.0);

    let sbp = parseNumericVital(vitals.sbp ?? vitals.bp_sys, null);
    if (sbp === null) {
      const bpStr = String(vitals.bp ?? vitals['Blood pressure'] ?? '120/80');
      sbp = parseNumericVital(bpStr.split('/')[0], 120);
    }

    // 1. Oxygen therapy & Central/Peripheral Cyanosis (SpO2 < 92% causes visible cyanosis)
    const oxygenActive = done.includes('oxygen') || Boolean(simState.oxygenActive);
    this.state.oxygenActive = oxygenActive;
    const cyanosis = spo2 < 92 ? Math.min(1.0, Math.max(0.0, (92 - spo2) / 12)) : 0.0;
    this.state.cyanosisLevel = Number(cyanosis.toFixed(2));

    // 2. Core Temperature -> Diaphoresis, Malar Flush, and Febrile Rigors
    const isFebrile = temp >= 38.0;
    const isHyperpyrexial = temp >= 38.8;
    const antipyreticOrAntimalarialGiven =
      done.includes('antipyretic') || done.includes('artesunate') || done.includes('antibiotics');
    const diaphoresis = isFebrile
      ? Math.min(1.0, 0.35 + (temp - 38.0) * 0.45)
      : (hr >= 120 ? 0.45 : 0.0);
    const flush = isFebrile ? Math.min(1.0, (temp - 37.5) * 0.5) : 0.0;
    const rigors = isHyperpyrexial && !antipyreticOrAntimalarialGiven;

    this.state.diaphoresisLevel = Number(diaphoresis.toFixed(2));
    this.state.flushLevel = Number(flush.toFixed(2));
    this.state.rigorsActive = rigors;

    // 3. Systolic BP -> Shock Pallor & Radial Pulse BPM
    const pallor = sbp < 95 ? Math.min(1.0, Math.max(0.0, (95 - sbp) / 30)) : 0.0;
    this.state.pallorLevel = Number(pallor.toFixed(2));

    // 4. Respiratory Rate & Case Acidosis -> Breathing Pattern
    let pattern = 'normal_vesicular';
    if (caseId === 'dka-001' && rr >= 24) {
      pattern = 'kussmaul_deep';
    } else if (rr >= 28 || spo2 < 90) {
      pattern = 'tachypnoeic_distress';
    } else if (rr >= 22) {
      pattern = caseId === 'surgical-abdomen-001' ? 'shallow_guarded' : 'laboured_orthopnoeic';
    } else if (rr <= 10) {
      pattern = 'slow_depressed';
    }
    this.setBreathingPattern(pattern, {
      respiratoryRate: rr,
      distress: rr >= 24 || spo2 < 91,
    });

    // 5. Clinical Status -> Emotion & Expression Coordination
    if (status.includes('improv') || status.includes('stabiliz') || (spo2 >= 95 && rr <= 22 && sbp >= 100)) {
      this.setEmotion('relieved');
    } else if (spo2 < 88 || rr >= 30 || sbp < 85) {
      this.setEmotion('distressed');
    } else if (isFebrile || hr >= 115) {
      this.setEmotion('in_pain');
    }

    // 6. Push synchronized physiological appearance to procedural anatomical rig
    if (this.patientRig) {
      this.patientRig.setOxygen?.(oxygenActive);
      this.patientRig.setCyanosis?.(this.state.cyanosisLevel);
      this.patientRig.setDiaphoresis?.(this.state.diaphoresisLevel);
      this.patientRig.setPhysiologyAppearance?.({
        cyanosis: this.state.cyanosisLevel,
        diaphoresis: this.state.diaphoresisLevel,
        pallorLevel: this.state.pallorLevel,
        flushLevel: this.state.flushLevel,
        rigorsActive: this.state.rigorsActive,
        pulseBpm: hr,
        respiratoryDistress: rr >= 24 || spo2 < 91,
      });
    }

    return this.getTelemetrySnapshot();
  }

  /**
   * Frame update loop for skeletal AnimationMixer, rigged GLB physiological
   * motion (breathing, blinking, gaze/rigors), and procedural patient rig.
   */
  update(deltaSeconds = 0.016, elapsedSeconds = 0) {
    if (this.mixer) {
      this.mixer.update(deltaSeconds);
    }

    if (this.isRiggedGlbAsset && this.glbRigInfo) {
      // 1. Thoracic respiratory cadence synchronized with live respiratoryRate
      const rrHz = Math.max(0.12, (this.state.respiratoryRate || 18) / 60);
      const distressBoost = this.state.respiratoryRate >= 24 ? 1.55 : 1.0;
      const breathWave = Math.sin(elapsedSeconds * Math.PI * 2 * rrHz);
      const chestSlot = this.glbRigInfo.bones.spine2 ? 'spine2' : (this.glbRigInfo.bones.spine1 ? 'spine1' : null);
      if (chestSlot) {
        const rigorPitch = this.state.rigorsActive ? Math.sin(elapsedSeconds * 50) * 0.012 : 0;
        applyBoneOffsetEuler(this.glbRigInfo, chestSlot, breathWave * 0.035 * distressBoost + rigorPitch, 0, 0);
      }

      // 2. Subtle natural head motion + gaze + febrile rigors
      if (this.glbRigInfo.bones.head) {
        const microYaw = this.state.isSpeaking
          ? Math.sin(elapsedSeconds * 3.1) * 0.045
          : Math.sin(elapsedSeconds * 0.55) * 0.018;
        const rigorYaw = this.state.rigorsActive ? Math.sin(elapsedSeconds * 48) * 0.014 : 0;
        applyBoneOffsetEuler(
          this.glbRigInfo,
          'head',
          -(this.state.gazeVector?.pitch || 0) * 0.45 + breathWave * 0.012,
          (this.state.gazeVector?.yaw || 0) * 0.45 + microYaw + rigorYaw,
          0
        );
      }

      // 3. Natural spontaneous blinking on ARKit avatars (unless eyes explicitly closed)
      if (!this.state.gazeVector?.eyesClosed && this.glbRigInfo.hasArkitMorphs) {
        this._blinkTimer -= deltaSeconds;
        let blink = 0;
        if (this._blinkTimer <= 0) {
          blink = this._blinkTimer > -0.14 ? Math.sin(((0 - this._blinkTimer) / 0.14) * Math.PI) : 0;
          if (this._blinkTimer <= -0.15) {
            this._blinkTimer = 3.2 + ((elapsedSeconds * 1.7) % 2.4);
          }
        }
        const baseDroop = this.state.expression === 'fatigued_droop' ? 0.42 : 0.0;
        const finalBlink = Math.max(baseDroop, blink);
        setGlbMorphWeight(this.morphTargetMeshes, 'eyeBlinkLeft', finalBlink);
        setGlbMorphWeight(this.morphTargetMeshes, 'eyeBlinkRight', finalBlink);
      }
    }

    if (this.patientRig?.update) {
      this.patientRig.update(elapsedSeconds);
    }
  }

  getTelemetrySnapshot() {
    return {
      ...this.state,
      isRiggedGlbAsset: this.isRiggedGlbAsset,
      renderMode: this.renderMode,
      activeGlbUrl: this.activeGlbUrl,
      glbCapabilities: this._getGlbCapabilities(),
      profile: this.currentProfile,
    };
  }
}
