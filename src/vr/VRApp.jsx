import React, { useEffect, useRef, useState, useCallback } from 'react';
import * as THREE from 'three';
import { RoomEnvironment } from 'three/examples/jsm/environments/RoomEnvironment.js';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { buildRoom } from './scene/room.js';
import { loadRawGlb } from './scene/assetLoader.js';
import { Panel } from './scene/panel.js';
import { ClinicalAdapter, VR_TESTS, VR_EXAMINATIONS, VR_INTERVENTIONS, VR_MANAGEMENT } from './clinical/adapter.js';
import { VoiceController, transcribeViaServer, speakRole } from './audio/voice.js';
import { requestClinicalCorrection } from '../services/dictationController.js';
import { LipSyncTimelinePlayer } from './digitalHuman/LipSyncTimelinePlayer.js';
import { StethoscopeAudio } from './audio/stethoscopeAudio.js';
import { PATIENT_PHENOTYPES } from './scene/patientModel.js';
import { XRHandModelFactory } from 'three/examples/jsm/webxr/XRHandModelFactory.js';
import { DefibrillatorModal } from './components/DefibrillatorModal.jsx';
import { AbgModal } from './components/AbgModal.jsx';
import { Ecg12LeadModal } from './components/Ecg12LeadModal.jsx';
import { SbarHandoverModal } from './components/SbarHandoverModal.jsx';
import { BedsideProcedureModal } from './components/BedsideProcedureModal.jsx';
import { AccessibilityModal } from './components/AccessibilityModal.jsx';
import {
  DEFAULT_ACCESSIBILITY_SETTINGS,
  ACCESSIBILITY_STANCES,
  calculateEyeHeight,
  resolveSubtitleStyle,
  handleKeyboardNavigation,
} from './clinical/accessibility.js';
import {
  probeWebXRSupport,
  startWebXRSession,
  endWebXRSession,
} from './clinical/webxrDevice.js';
import { VrProfiler } from './scene/profiler.js';
import AnimatedAuthModal from '../components/AnimatedAuthModal.jsx';
import { canLaunchVr, EDUCATOR_ROLES, getRoleMeta, hasPermission } from '../config/roles.js';

const DEFAULT_CASE = new URLSearchParams(location.search).get('case') || 'respiratory-severe-001';
const DEPARTMENTS = {
  resus: {
    id: 'resus',
    name: 'Emergency Resus',
    subtitle: 'Bay 04 · High Acuity',
    badge: 'RESUS · HIGH ACUITY (NEWS2: 11)',
    badgeColor: '#dc2626',
    icon: '⚡',
  },
  medical: {
    id: 'medical',
    name: 'Acute Medical',
    subtitle: 'Bed 12 · Adult Inpatient',
    badge: 'WARD · ACUTE ADMISSION',
    badgeColor: '#0284c7',
    icon: '🏥',
  },
  icu: {
    id: 'icu',
    name: 'Intensive Care (ICU)',
    subtitle: 'Bed 02 · Level 3 Critical Care',
    badge: 'ICU · LEVEL 3 CRITICAL CARE',
    badgeColor: '#7c3aed',
    icon: '🩺',
  },
  obs: {
    id: 'obs',
    name: 'Maternal & Obs',
    subtitle: 'Bed 05 · Maternal-Fetal Unit',
    badge: 'MATERNAL · HIGH RISK OBSTETRICS',
    badgeColor: '#db2777',
    icon: '🤰',
  },
  rad: {
    id: 'rad',
    name: 'Radiology / PACS',
    subtitle: 'Suite 01 · Diagnostic Imaging',
    badge: 'PACS · DIAGNOSTIC IMAGING SUITE',
    badgeColor: '#059669',
    icon: '🩻',
  },
};

const STANCES = {
  'bedside-right': {
    cam: [0.82, 1.56, -0.58],
    target: [0.0, 1.32, -1.32],
    panelPos: [1.32, 1.34, -1.28],
    panelRot: -0.88,
    label: 'Bedside Right (OSCE Standard Exam)',
  },
  'bedside-left': {
    cam: [-0.82, 1.56, -0.58],
    target: [0.0, 1.32, -1.32],
    panelPos: [-1.25, 1.34, -1.28],
    panelRot: 0.88,
    label: 'Bedside Left',
  },
  'face-airway': {
    cam: [0.22, 1.56, -0.78],
    target: [0.0, 1.48, -1.38],
    panelPos: [1.22, 1.34, -1.15],
    panelRot: -0.92,
    label: 'Close-up Airway & Facial Inspection',
  },
  'foot-of-bed': {
    cam: [0.0, 1.60, 0.68],
    target: [0.0, 1.24, -1.38],
    panelPos: [1.22, 1.34, -0.25],
    panelRot: -0.72,
    label: 'Foot of Bed (Team Overview)',
  },
  'back-exam': {
    cam: [0.48, 1.52, -2.02],
    target: [0.0, 1.30, -1.38],
    panelPos: [1.18, 1.34, -1.80],
    panelRot: -1.25,
    label: 'Posterior Chest (Back Auscultation)',
  },
};

const QUICK = [
  ['Introduce & Consent', "Hello, I am the doctor looking after you today. Can you tell me your name, and may I ask you a few questions and examine you?"],
  ['When started?', 'When did your cough and breathing difficulty start, and how has it changed?'],
  ['Chest pain / symptoms', 'Do you have any chest pain when you breathe in, or any other symptoms?'],
  ['Medications & allergies', 'Do you have any medical conditions, take regular medicines, or have any allergies?'],
];
const INDICATIONS = [
  'Assess oxygenation and respiratory failure',
  'Assess suspected pneumonia and inflammatory response',
  'Assess end-organ function and hydration status',
  'Blood cultures before antibiotics if no delay in treatment',
];
const NAV = [
  ['talk', 'Talk'],
  ['exam', 'Examine'],
  ['treat', 'Treat / Stabilize'],
  ['tests', 'Investigations'],
  ['ehr', 'EHR & SBAR'],
  ['decide', 'Decide'],
  ['exit', 'Exit VR'],
];
const STATE_LABEL = { idle: 'Ready', listening: 'Listening…', processing: 'Processing…', responding: 'Patient responding', error: 'Retry' };

export default function VRApp() {
  const mountRef = useRef(null);
  const eng = useRef({});
  const [vrAccount, setVrAccount] = useState(null);
  const [vrAuthChecking, setVrAuthChecking] = useState(true);
  const [hudTab, setHudTab] = useState('examine');
  const [xr, setXr] = useState({ checked: false, vr: false, mode: 'desktop-3d', reason: 'checking', userMessage: '' });
  const [webglUnavailable, setWebglUnavailable] = useState(false);
  const [pendingDictation, setPendingDictation] = useState(null);
  const [vrDictationLang, setVrDictationLang] = useState('en');
  const [ui, setUi] = useState({
    page: 'start',
    voice: 'idle',
    caption: 'Start the encounter to enter the virtual consultation room.',
    error: '',
    busy: false,
    vitals: null,
    statusLabel: 'UNSTABLE',
    clockMin: 0.0,
    oxygenActive: false,
    pulseOxAttached: false,
    phenotype: 'black-male',
    department: 'resus',
    currentStance: 'bedside-right',
    lastResult: null,
    lastFinding: null,
    indication: 0,
    differential: [],
    diagnosis: '',
    reasoning: '',
    management: [],
    sbar: { situation: '', background: '', assessment: '', recommendation: '' },
    report: null,
    inVR: false,
    telemetrySound: true,
  });
  const [text, setText] = useState('');
  const [isDefibOpen, setIsDefibOpen] = useState(false);
  const [isAbgOpen, setIsAbgOpen] = useState(false);
  const [isEcgOpen, setIsEcgOpen] = useState(false);
  const [isSbarOpen, setIsSbarOpen] = useState(false);
  const [isProcedureOpen, setIsProcedureOpen] = useState(false);
  const [activeProcedureKey, setActiveProcedureKey] = useState('iv_cannulation');
  const [isAccessibilityOpen, setIsAccessibilityOpen] = useState(false);
  const [avatarMode, setAvatarMode] = useState('procedural'); // 'procedural' | 'glb' (truthful render mode)
  const [avatarLabel, setAvatarLabel] = useState('Procedural Rig (No Bundled GLB)');
  const glbFileInputRef = useRef(null);
  const activeGlbBlobUrlRef = useRef(null);
  const [accessibilitySettings, setAccessibilitySettings] = useState(() => {
    try {
      const saved = typeof localStorage !== 'undefined' ? localStorage.getItem('bestie_accessibility_settings') : null;
      return saved ? { ...DEFAULT_ACCESSIBILITY_SETTINGS, ...JSON.parse(saved) } : DEFAULT_ACCESSIBILITY_SETTINGS;
    } catch {
      return DEFAULT_ACCESSIBILITY_SETTINGS;
    }
  });
  const accessibilitySettingsRef = useRef(accessibilitySettings);
  accessibilitySettingsRef.current = accessibilitySettings;
  const uiRef = useRef(ui); uiRef.current = ui;
  const vrAccountRef = useRef(vrAccount); vrAccountRef.current = vrAccount;
  const patch = useCallback((p) => setUi((u) => ({ ...u, ...(typeof p === 'function' ? p(u) : p) })), []);

  const handleUpdateAccessibilitySettings = useCallback((newSettings) => {
    setAccessibilitySettings(newSettings);
    try {
      localStorage.setItem('bestie_accessibility_settings', JSON.stringify(newSettings));
    } catch { }
    const eyeY = calculateEyeHeight(newSettings);
    const { rig, camera, renderer, controls } = eng.current;
    if (renderer?.xr?.isPresenting) {
      if (rig) {
        const floorOffset = newSettings.seatedMode
          ? (newSettings.heightOffset || -0.35)
          : (newSettings.heightOffset || 0.0);
        rig.position.y = floorOffset;
      }
    } else if (camera) {
      camera.position.y = eyeY;
      if (controls) {
        controls.update();
      }
    }
  }, []);

  // Safe executor for clinical async actions
  const act = useCallback(async (fn, retry) => {
    eng.current.retry = retry; patch({ busy: true, error: '' });
    try { await fn(); } catch (e) {
      patch({ error: (e.message || 'Action failed.') + (e.retryable ? ' Check the network and retry.' : '') });
    } finally { patch({ busy: false }); }
  }, [patch]);

  // Bedside Stance Switcher (Walk & Stand in clinical examination positions)
  const setCameraStance = useCallback((stanceKey) => {
    const st = STANCES[stanceKey] || STANCES['bedside-right'];
    const { camera, rig, panel, controls, renderer } = eng.current;
    if (!camera) return;

    const acc = accessibilitySettingsRef.current;
    const comfortOffset = (acc?.seatedMode ? -0.28 : 0) + (Number(acc?.heightOffset) || 0);

    if (renderer?.xr?.isPresenting) {
      if (rig) {
        const floorOffset = acc?.seatedMode
          ? (acc?.heightOffset || -0.35)
          : (acc?.heightOffset || 0.0);
        rig.position.set(st.cam[0], floorOffset, st.cam[2]);
      }
    } else {
      const clampedY = Math.max(0.95, Math.min(2.55, st.cam[1] + comfortOffset));
      camera.position.set(st.cam[0], clampedY, st.cam[2]);
      if (controls) {
        controls.target.set(st.target[0], st.target[1], st.target[2]);
        controls.update();
      } else {
        camera.lookAt(st.target[0], st.target[1], st.target[2]);
      }
    }

    if (panel?.mesh) {
      panel.mesh.position.set(st.panelPos[0], st.panelPos[1], st.panelPos[2]);
      panel.mesh.rotation.y = st.panelRot;
    }

    patch({ currentStance: stanceKey, caption: `Position: ${st.label}` });
  }, [patch]);

  // Sync bedside monitor & 3D avatar with current clinical state
  const syncState = useCallback((state) => {
    if (!state) return;
    const vitals = state.vitals || eng.current.vitals;
    const status = state.status || 'unstable';
    const clock = typeof state.clock === 'number' ? state.clock : 0.0;
    const oxy = eng.current.adapter?.completedInterventions.includes('oxygen') || false;

    patch({ vitals, statusLabel: status, clockMin: clock, oxygenActive: oxy });
    eng.current.room?.monitor.draw(vitals, status, clock, oxy);

    if (vitals && (vitals.rr || vitals['Respiratory rate'])) {
      const rr = parseInt(vitals.rr || vitals['Respiratory rate'], 10);
      eng.current.room?.patient.setBreathing(rr);
    }
    eng.current.room?.patient.setOxygen(oxy);
    eng.current.room?.patient.controller?.syncFromPhysiologyState({
      ...state,
      vitals,
      status,
      oxygenActive: oxy,
      done_interventions: eng.current.adapter?.completedInterventions || state.done_interventions || [],
    });

    // Dynamic pitch-modulated telemetry tone (Philips IntelliVue)
    if (vitals && (vitals.hr || vitals['Heart rate'])) {
      const hr = parseInt(vitals.hr || vitals['Heart rate'], 10);
      const spo2 = parseInt(vitals.spo2 || vitals['Oxygen saturation'] || (oxy ? '95' : '88'), 10);
      if (eng.current.stethAudio?.telemetryActive) {
        eng.current.stethAudio.startTelemetryTone(hr, spo2);
      }
    }
  }, [patch]);

  // Live Hospital Department Transfer
  const switchDepartment = useCallback(async (newDept) => {
    if (!DEPARTMENTS[newDept]) return;
    const { scene } = eng.current;
    if (!scene) return;

    if (eng.current.adapter?.active) {
      try {
        patch({ busy: true });
        const res = await eng.current.adapter.transferPatient({
          toDepartment: newDept,
          reasonForTransfer: `Clinical evaluation and ongoing monitoring in ${DEPARTMENTS[newDept].name}`,
          sbar: uiRef.current.sbar && uiRef.current.sbar.situation ? uiRef.current.sbar : undefined,
        });
        if (res?.patient_status) {
          syncState(res.patient_status);
        }
      } catch (err) {
        patch({
          busy: false,
          error: (err.message || 'Department transfer rejected.') +
            (err.message && err.message.includes('SBAR') ? ' (Please complete SBAR Handover before transferring to an Inpatient/ICU unit)' : ''),
        });
        return;
      } finally {
        patch({ busy: false });
      }
    }

    if (eng.current.room) {
      scene.remove(eng.current.room.root);
      eng.current.room.root.traverse((obj) => {
        if (obj.geometry) obj.geometry.dispose();
        if (obj.material) {
          if (Array.isArray(obj.material)) obj.material.forEach((m) => m.dispose());
          else obj.material.dispose();
        }
      });
    }

    const currentPheno = uiRef.current.phenotype || 'black-male';
    const room = buildRoom(currentPheno, newDept);
    scene.add(room.root);
    eng.current.room = room;

    room.monitor.draw(eng.current.vitals, uiRef.current.statusLabel, uiRef.current.clockMin, uiRef.current.oxygenActive);
    if (uiRef.current.oxygenActive) room.patient.setOxygen(true);
    if (uiRef.current.pulseOxAttached) room.patient.setPulseOx(true);

    patch({ department: newDept, caption: `Department transferred to ${DEPARTMENTS[newDept].name} (${DEPARTMENTS[newDept].subtitle}).`, error: '' });
  }, [patch, syncState]);

  const changePhenotype = useCallback((newKey) => {
    if (!PATIENT_PHENOTYPES[newKey]) return;
    eng.current.room?.patient.setPhenotype(newKey);
    eng.current.room?.patient.controller?.loadPatientAppearance(newKey, { applyBaselinePathology: false });
    setAvatarMode('procedural');
    setAvatarLabel('Procedural Rig');
    patch({ phenotype: newKey, caption: `Patient appearance updated: ${PATIENT_PHENOTYPES[newKey].label}` });
  }, [patch]);

  // Live local photorealistic rigged `.glb` human previewer (Avaturn / MetaPerson / Blender MPFB2)
  const handleLoadPatientGlbFile = useCallback(async (ev) => {
    const file = ev.target?.files?.[0];
    if (ev.target) ev.target.value = '';
    if (!file) return;

    const controller = eng.current.room?.patient?.controller;
    if (!controller) return;

    patch({ busy: true, error: '', caption: `Loading photorealistic human GLB (${file.name})…` });
    try {
      if (activeGlbBlobUrlRef.current) {
        URL.revokeObjectURL(activeGlbBlobUrlRef.current);
      }
      const blobUrl = URL.createObjectURL(file);
      activeGlbBlobUrlRef.current = blobUrl;

      const loaded = await controller.loadPatientAppearance(uiRef.current.phenotype || DEFAULT_CASE, {
        glbUrl: blobUrl,
        assetLoader: loadRawGlb,
        applyBaselinePathology: false,
      });

      if (loaded?.isRiggedGlbAsset) {
        const caps = loaded.glbCapabilities || {};
        const detail = [
          caps.boneCount ? `${caps.boneCount} bones` : null,
          caps.morphCount ? `${caps.morphCount} morphs` : null,
          caps.hasArkitMorphs ? 'ARKit' : (caps.hasOculusVisemes ? 'Oculus Visemes' : null),
        ].filter(Boolean).join(' · ');
        setAvatarMode('glb');
        setAvatarLabel(`Rigged GLB${detail ? ` (${detail})` : ''}`);
        setCameraStance('face-airway');
        patch({
          caption: `Loaded photorealistic GLB human "${file.name}"${detail ? ` (${detail})` : ''}. Ready for live lip-sync & examination.`,
        });
      } else {
        throw new Error('Selected file did not contain a valid 3D scene.');
      }
    } catch (err) {
      patch({
        error: `Could not load GLB "${file.name}": ${err?.message || 'Invalid glTF/GLB file.'}`,
      });
    } finally {
      patch({ busy: false });
    }
  }, [patch, setCameraStance]);

  const handleResetPatientRig = useCallback(() => {
    eng.current.room?.patient?.controller?.unloadGlbAsset?.();
    if (activeGlbBlobUrlRef.current) {
      URL.revokeObjectURL(activeGlbBlobUrlRef.current);
      activeGlbBlobUrlRef.current = null;
    }
    setAvatarMode('procedural');
    setAvatarLabel('Procedural Rig');
    patch({ caption: 'Restored built-in procedural anatomical patient rig.' });
  }, [patch]);

  const askPatient = useCallback((q) => act(async () => {
    patch({ caption: `You: ${q}` });
    const reply = await eng.current.adapter.ask(q);
    const turn = eng.current.adapter.lastDialogueTurn;
    patch({ caption: `Patient: ${reply}`, activeSpeaker: 'patient' });
    const emotion = turn?.emotion || 'calm';
    if (turn?.emotion) {
      eng.current.room?.patient.controller?.setEmotion(turn.emotion);
    }
    const lipSync = new LipSyncTimelinePlayer(turn?.viseme_timeline || [], {
      alignmentMethod: 'g2p_audio_envelope_sync',
      emotion,
    });
    const controller = eng.current.room?.patient.controller;
    await eng.current.voice.respond(reply, uiRef.current.phenotype, {
      caseId: uiRef.current.caseId || 'respiratory-severe-001',
      emotion,
      includeAlignment: true,
      sessionId: eng.current.adapter?.sessionId || null,
      onStart: (meta) => {
        if (meta?.visemeTimeline?.length) {
          lipSync.load(meta.visemeTimeline, {
            alignmentMethod: meta.alignmentMethod || 'provider_timestamps',
            emotion,
          });
        }
        eng.current.room?.patient.setTalking(true);
      },
      onTick: ({ currentTimeMs, durationMs, rmsAmplitude }) => {
        const frame = lipSync.sample({ currentTimeMs, durationMs, rmsAmplitude });
        controller?.applyLipSyncFrame?.(frame);
      },
      onEnd: () => {
        lipSync.reset();
        controller?.resetLipSync?.();
        eng.current.room?.patient.setTalking(false);
      },
    });
    lipSync.reset();
    controller?.resetLipSync?.();
    eng.current.room?.patient.setTalking(false);
    patch({ activeSpeaker: 'none' });
    try {
      const st = await eng.current.adapter.getState();
      syncState(st);
    } catch { /* ignore non-blocking sync */ }
  }, () => askPatient(q)), [act, patch, syncState]);

  const triggerHapticPulse = useCallback((intensity = 0.6, durationMs = 45) => {
    try {
      const session = eng.current.renderer?.xr?.getSession();
      if (!session) return;
      for (const source of session.inputSources || []) {
        if (source.gamepad?.hapticActuators?.length > 0) {
          source.gamepad.hapticActuators[0].pulse(intensity, durationMs);
        }
      }
    } catch { /* ignore non-blocking haptic error */ }
  }, []);

  // Clinical Verbal Commands (Student instructs, Patient complies)
  const commandPatient = useCallback((cmdKey) => act(async () => {
    const patient = eng.current.room?.patient;
    const audio = eng.current.stethAudio;
    const voice = eng.current.voice;

    if (cmdKey === 'breathe') {
      patch({ caption: 'Doctor: "Take a deep breath in through your mouth."' });
      patient?.takeDeepBreath();
      audio?.playDeepInspiration(2.5);
      await voice.respond("Taking a deep breath in, doctor...", uiRef.current.phenotype);
      patch({ caption: 'Patient compliance: Deep inspiration. Bilateral asymmetric chest wall expansion, prolonged expiratory phase, coarse right basal crepitations.' });
    } else if (cmdKey === 'ah') {
      patch({ caption: 'Doctor: "Open your mouth and say \'Ah\'."' });
      patient?.openMouth();
      audio?.playSayAh(2.0);
      await voice.respond("Aaaaaah...", uiRef.current.phenotype);
      patch({ caption: 'Oral Cavity: Pharynx moist, tonsils non-hypertrophic, uvula midline, dry coated tongue, airway patent.' });
    } else if (cmdKey === 'turn_head') {
      patch({ caption: 'Doctor: "Can you turn your head to the left?"' });
      patient?.turnHead('left');
      await voice.respond("Turning to the left, doctor...", uiRef.current.phenotype);
      patch({ caption: 'Neck Inspection: JVP elevated 3cm above sternal angle at 45°. Rapid carotid upstroke.' });
    } else if (cmdKey === 'sit_forward') {
      patch({ caption: 'Doctor: "Can you sit forward so I can examine your back?"' });
      patient?.sitForward();
      setCameraStance('back-exam');
      await voice.respond("Yes doctor... leaning forward... ah, taking it slowly...", uiRef.current.phenotype);
      patch({ caption: 'Patient sits forward: Thoracic spine straight, posterior lung bases exposed. Auscultation available.' });
    } else if (cmdKey === 'lie_back') {
      patch({ caption: 'Doctor: "You can lean back and rest now."' });
      patient?.lieBack();
      setCameraStance('bedside-right');
      await voice.respond("Thank you doctor, resting back now.", uiRef.current.phenotype);
      patch({ caption: 'Patient reclined back to 45° semi-recumbent posture.' });
    } else if (cmdKey === 'squeeze') {
      patch({ caption: 'Doctor: "Squeeze both of my hands as hard as you can."' });
      patient?.squeezeFingers();
      await voice.respond("Squeezing now, doctor...", uiRef.current.phenotype);
      patch({ caption: 'Motor Power: 5/5 bilateral symmetric handgrip strength. Sensation intact.' });
    } else if (cmdKey === 'crt') {
      patch({ caption: 'Doctor: Testing capillary refill on right hand nail bed.' });
      patient?.testCapillaryRefill();
      patch({ caption: 'Capillary Refill Time (CRT): Pressed nail blanches white, flushes back to pink in 1.6s (< 2s Normal Perfusion).' });
    }
  }, () => commandPatient(cmdKey)), [act, patch, setCameraStance]);

  const examinePatient = useCallback((actionKey) => act(async () => {
    let res = null;
    try {
      res = await eng.current.adapter.examine(actionKey);
    } catch {
      // Anatomical surface landmark findings
      const findingMap = {
        'auscultate:aortic': 'Aortic Area (2nd R ICS, Sternal Edge): Crisp S1, accentuated S2. No systolic ejection murmur radiating to carotids.',
        'auscultate:pulmonic': 'Pulmonic Area (2nd L ICS, Sternal Edge): Normal pulmonary component of S2 with physiological inspiratory splitting.',
        'auscultate:erbs': "Erb's Point (3rd L ICS, Sternal Edge): Dual heart sounds present; no early diastolic regurgitant murmur.",
        'auscultate:tricuspid': 'Tricuspid Area (4th/5th L Lower Sternal Border): Normal S1 and S2; no tricuspid regurgitation or right-sided gallop.',
        'auscultate:mitral': 'Mitral Apex (5th L ICS, Mid-Clavicular Line): S1 loud, tachycardic at 124 bpm. No pansystolic murmur radiating to axilla.',
        'auscultate:right_upper': 'Right Upper Lobe (1st/2nd ICS Anterior): Vesicular breath sounds with transmitted upper airway sounds.',
        'auscultate:left_upper': 'Left Upper Lobe (1st/2nd ICS Anterior): Clear vesicular breath sounds; no adventitious sounds.',
        'auscultate:right_middle': 'Right Middle Lobe (4th ICS Anterior MCL): Vesicular breath sounds; no wheezing or consolidation.',
        'auscultate:right_lower': 'Right Lower Lobe Base: Coarse inspiratory crackles (crepitations) and bronchial breath sounds consistent with consolidation.',
        'auscultate:left_lower': 'Left Lower Lobe Base: Vesicular breath sounds throughout; no crackles or wheezes.',
        'auscultate:post_right_base': 'Posterior Right Base: Marked coarse late-inspiratory crepitations and increased vocal resonance (bronchophony).',
        'auscultate:post_left_base': 'Posterior Left Base: Normal vesicular breath sounds.',
        'auscultate:post_interscapular': 'Interscapular Region: Bronchovesicular breath sounds without stridor or wheeze.',
        'palpate:radial': 'Right Radial Pulse: Tachycardic at 124 bpm, bounding peripheral pulse volume, regular rhythm.',
        'palpate:carotid': 'Carotid Arteries: Strong, rapid pulse waveform without bruits.',
        'palpate:temperature': 'Tactile Core Temperature (Forehead): Marked pyrexia (39.1 °C); skin is burning hot to touch with profuse cold diaphoresis.',
        'palpate:pupils': 'Pupillary Light Reflex: Bilateral 4mm pupils constrict briskly to 2mm under direct penlight stimulus; consensual reflex intact.',
        'palpate:trachea': 'Tracheal Palpation: Trachea is central within the suprasternal notch; no deviation, stridor, or subcutaneous emphysema.',
        'palpate:edema': 'Pre-Tibial Palpation: Firm pressure over lower tibia demonstrates Grade 2+ pitting indentation (~3mm depth, 4s rebound).',
        'palpate:abdomen': 'Abdominal Palpation: Soft abdomen with mild voluntary epigastric guarding due to coughing. No rebound or peritonitis.',
        'inspect:general': 'General Appearance: Patient is ill-looking, diaphoretic with forehead cold sweats, flushed (Temp 39.1°C), tachypnoeic at 32/min using intercostal accessory muscles.',
        'inspect:jvp': 'Neck & JVP: JVP elevated ~3cm above sternal angle at 45° elevation. Carotid pulse rapid and bounding.',
        'inspect:respiratory_effort': 'Respiratory Effort: RR 32/min, shallow breathing with accessory muscle use (sternocleidomastoid tensing), asymmetrical right lower expansion.',
        'inspect:hands': 'Hands & Periphery: Warm and moist, no peripheral cyanosis, no clubbing or splinter hemorrhages. Palmar erythema absent.',
        'inspect:wristband': 'Patient Identification Band: Confirmed SMITH, JOHN · DOB 14-04-1978 · NHS 492 819 0281 · Allergy Alert: PENICILLIN.',
        'inspect:iv': 'Intravenous Access: 20G pink cannula in right hand dorsum is patent, no phlebitis, clean transparent Tegaderm dressing.',
        'test:crt': 'Capillary Refill Time (CRT): Pressed right nail bed blanches white and briskly refills to pink in 1.6s (Normal < 2s).',
        'inspect:burn': 'Burn Assessment: Partial-thickness dermal burn with fluid-filled tense blisters and perioral carbon soot. Audible inspiratory stridor.',
        'inspect:wound': 'Traumatic Wound: Severe blunt chest contusion, gaping forearm laceration with active venous oozing, and stabilized SAM pelvic binder.',
        'inspect:emesis': 'Bedside kidney dish contains yellow-green bilious vomitus (~150 mL).',
        'tool:ultrasound': 'Bedside eFAST Ultrasound: Subxiphoid pericardial view clear, no hemopericardium. Morrison’s pouch and splenorenal recess clear without free fluid.',
        'tool:ctg': 'Cardiotocography (CTG): Baseline FHR 140 bpm, moderate variability (10-15 bpm), reassuring accelerations present, no decelerations. Tocography 3 contractions / 10 min.',
        'tool:pacs': 'PACS Diagnostic Station: Diagnostic Chest X-ray & Axial CT loaded. Right lower lobe dense alveolar consolidation with patent air bronchograms. No pneumothorax.',
        'tool:wall_diagnostic': 'Wall Diagnostic Center: Welch Allyn coaxial ophthalmoscope and macroview otoscope charged and ready for fundoscopy and otoscopy.',
        'tool:mayo_stand': 'Mayo Surgical Stand: Sterile field prepared with 14G emergency decompression cannula, sterile scalpels, hemostats, and Atrium chest drainage canister.',
        'tool:infant_warmer': 'Neonatal Radiant Warmer: Overhead quartz heating unit set to 36.5°C servo-control. Resuscitation neopuff T-piece and suction primed.',
      };
      res = { finding: findingMap[actionKey] || 'Physical examination completed.' };
    }

    patch({ lastFinding: res.finding, caption: `Examination: ${res.finding}` });

    // Auscultation audio synthesis & physical Quest controller haptic vibration
    const hr = parseInt(uiRef.current.vitals?.hr || '124', 10);
    if (actionKey === 'auscultate:right_lower' || actionKey === 'auscultate:right_base' || actionKey === 'auscultate:post_right_base') {
      eng.current.stethAudio?.playCrackles(4.5);
    } else if (actionKey.startsWith('auscultate:mitral') || actionKey.startsWith('auscultate:aortic') || actionKey.startsWith('auscultate:pulmonic') || actionKey.startsWith('auscultate:erbs') || actionKey.startsWith('auscultate:tricuspid')) {
      eng.current.stethAudio?.playHeartSounds(4.0, hr);
      triggerHapticPulse(0.7, 50);
    } else if (actionKey === 'palpate:radial') {
      eng.current.room?.patient.palpateRadialPulse();
      eng.current.stethAudio?.playRadialPulse(3.5, hr);
      triggerHapticPulse(0.85, 45);
      setTimeout(() => triggerHapticPulse(0.5, 30), (60 / hr) * 350);
    } else if (actionKey === 'palpate:carotid') {
      eng.current.stethAudio?.playHeartSounds(3.5, hr);
      triggerHapticPulse(0.85, 45);
    } else if (actionKey === 'palpate:pupils') {
      eng.current.room?.patient.shinePenlight();
      eng.current.stethAudio?.playPenlightClick();
    } else if (actionKey === 'palpate:temperature') {
      const tInfo = eng.current.room?.patient.checkTemperature?.();
      if (tInfo) patch({ caption: `Tactile Assessment: ${tInfo.temp} · ${tInfo.sweat}` });
    } else if (actionKey === 'palpate:edema') {
      eng.current.room?.patient.checkEdema?.();
    } else if (actionKey === 'palpate:abdomen') {
      eng.current.room?.patient.triggerPainWince?.();
      eng.current.stethAudio?.playPainGroan();
    } else if (actionKey === 'inspect:burn') {
      eng.current.stethAudio?.playStridor(3.5);
    } else if (actionKey === 'test:crt') {
      eng.current.room?.patient.testCapillaryRefill();
    } else if (actionKey.startsWith('auscultate:')) {
      eng.current.stethAudio?.playVesicular(4.0);
    }

    if (actionKey === 'measure:spo2') {
      eng.current.room?.patient.setPulseOx(true);
      patch({ pulseOxAttached: true });
    }
    if (res.state) syncState(res.state);
  }, () => examinePatient(actionKey)), [act, patch, syncState, triggerHapticPulse]);

  const intervenePatient = useCallback((actionKey) => act(async () => {
    const res = await eng.current.adapter.intervene(actionKey);
    const label = res.already ? `${res.label} (already active)` : `${res.label} administered.`;
    patch({ caption: `Intervention: ${label}` });

    if (actionKey === 'oxygen') {
      eng.current.room?.patient.setOxygen(true);
      eng.current.stethAudio?.startOxygenFlow();
      patch({ oxygenActive: true });
      const nurse = eng.current.room?.nurse;
      speakRole('Doctor, 15L non-rebreather oxygen mask is fitted. SpO2 rising to 95%.', 'nurse', {
        onStart: () => nurse?.setSpeaking(true),
        onEnd: () => nurse?.setSpeaking(false),
      });
    } else if (actionKey === 'fluids') {
      eng.current.stethAudio?.playIvFluidFlow();
      const nurse = eng.current.room?.nurse;
      speakRole('500 mL normal saline bolus running wide open through the 20G cannula. Blood pressure is responding.', 'nurse', {
        onStart: () => nurse?.setSpeaking(true),
        onEnd: () => nurse?.setSpeaking(false),
      });
    } else if (actionKey === 'antibiotics') {
      eng.current.stethAudio?.playSyringeInjection();
      const nurse = eng.current.room?.nurse;
      speakRole('Empiric IV antibiotics running. Blood culture bottles were labeled and dispatched.', 'nurse', {
        onStart: () => nurse?.setSpeaking(true),
        onEnd: () => nurse?.setSpeaking(false),
      });
    } else if (actionKey === 'escalate') {
      const consultant = eng.current.room?.consultant;
      speakRole('I have joined the resuscitation team. Let us review the ABCDE survey, verify blood gas results, and proceed with definitive care.', 'consultant', {
        onStart: () => consultant?.setSpeaking(true),
        onEnd: () => consultant?.setSpeaking(false),
      });
    }

    if (res.state) syncState(res.state);
  }, () => intervenePatient(actionKey)), [act, patch, syncState]);

  const performAbcdeAssessment = useCallback((domain) => {
    const hr = parseInt(uiRef.current.vitals?.hr || '124', 10);
    const room = eng.current.room;

    if (domain === 'airway') {
      room?.patient.takeDeepBreath();
      eng.current.stethAudio?.playDeepInspiration();
      eng.current.stethAudio?.playAbcdeConsoleBeep(true);
      room?.abcdeStation?.updateSurveyStatus('airway', 'ASSESSED', 'Airway patent, vocalising clearly, no stridor.');
      const nurse = room?.nurse;
      const text = 'Airway is patent and self-maintained. Vocal sounds are clear with no stridor or pooling secretions.';
      patch({ caption: `[A] Airway: ${text}` });
      speakRole(text, 'nurse', {
        onStart: () => nurse?.setSpeaking(true),
        onEnd: () => nurse?.setSpeaking(false),
      });
    } else if (domain === 'breathing') {
      eng.current.stethAudio?.playCrackles(4.0);
      eng.current.stethAudio?.playAbcdeConsoleBeep(false);
      room?.abcdeStation?.updateSurveyStatus('breathing', 'ASSESSED', 'RR 32 tachypnoeic, intercostal retractions, SpO2 88%, RLL crackles.');
      const nurse = room?.nurse;
      const text = 'Respiratory rate is 32. Tachypnoeic with marked intercostal retractions. Right basal coarse inspiratory crackles. High-flow oxygen is indicated.';
      patch({ caption: `[B] Breathing: ${text}` });
      speakRole(text, 'nurse', {
        onStart: () => nurse?.setSpeaking(true),
        onEnd: () => nurse?.setSpeaking(false),
      });
    } else if (domain === 'circulation') {
      room?.patient.testCapillaryRefill();
      room?.patient.palpateRadialPulse();
      eng.current.stethAudio?.playRadialPulse(3.5, hr);
      eng.current.stethAudio?.playAbcdeConsoleBeep(false);
      room?.abcdeStation?.updateSurveyStatus('circulation', 'ASSESSED', 'HR 124 bpm, BP 86/54, CRT 4s (prolonged), 20G IV right hand.');
      const nurse = room?.nurse;
      const text = 'Heart rate 124, BP 86 over 54. Capillary refill is prolonged at 4 seconds. 20G IV cannula is patent. Crystalloid fluid challenge recommended.';
      patch({ caption: `[C] Circulation: ${text}` });
      speakRole(text, 'nurse', {
        onStart: () => nurse?.setSpeaking(true),
        onEnd: () => nurse?.setSpeaking(false),
      });
    } else if (domain === 'disability') {
      room?.patient.shinePenlight();
      eng.current.stethAudio?.playPenlightClick();
      eng.current.stethAudio?.playAbcdeConsoleBeep(true);
      room?.abcdeStation?.updateSurveyStatus('disability', 'ASSESSED', 'AVPU: Alert, GCS 15 (E4V5M6), Pupils PEARL 3mm, BM 6.2 mmol/L.');
      const student = room?.studentPeer;
      const text = 'Patient is Alert on the AVPU scale, GCS 15. Pupils 3mm, equal and briskly reactive to light (PEARL). Blood glucose is 6.2 millimoles per litre.';
      patch({ caption: `[D] Disability: ${text}` });
      speakRole(text, 'student', {
        onStart: () => student?.setSpeaking(true),
        onEnd: () => student?.setSpeaking(false),
      });
    } else if (domain === 'exposure') {
      room?.patient.triggerPainWince();
      eng.current.stethAudio?.playPainGroan();
      eng.current.stethAudio?.playAbcdeConsoleBeep(false);
      room?.abcdeStation?.updateSurveyStatus('exposure', 'ASSESSED', 'Temp 39.1°C pyrexial, diaphoretic, voluntary abdominal guarding, no rash.');
      const consultant = room?.consultant;
      const text = 'Core temperature 39.1°C pyrexial. Generalized voluntary guarding without peritonism. No rash or calf swelling. Ensure septic workup and blood cultures are prioritized.';
      patch({ caption: `[E] Exposure: ${text}` });
      speakRole(text, 'consultant', {
        onStart: () => consultant?.setSpeaking(true),
        onEnd: () => consultant?.setSpeaking(false),
      });
    }
  }, [patch]);

  const administerMedication = useCallback(async (medKey) => {
    const medMap = {
      ceftriaxone: {
        id: 'ceftriaxone',
        name: 'Ceftriaxone',
        dose: '2g',
        route: 'IV',
        indication: 'Severe Community-Acquired Pneumonia and Sepsis',
        callout: 'Ceftriaxone 2 grams IV is connected and infusing. Blood cultures drawn beforehand.',
      },
      artesunate: {
        id: 'artesunate',
        name: 'Artesunate',
        dose: '120mg',
        route: 'IV',
        indication: 'Severe Falciparum Malaria Protocol',
        callout: 'Artesunate 120 milligrams IV administered slow push per severe malaria guidelines.',
      },
      salbutamol: {
        id: 'salbutamol',
        name: 'Salbutamol',
        dose: '5mg',
        route: 'Nebulized',
        indication: 'Acute Bronchospasm and Wheeze',
        callout: 'Salbutamol 5 milligrams nebulizer active, driven with 6 litres of oxygen.',
      },
      fluids: {
        id: 'fluids',
        name: '0.9% Normal Saline',
        dose: '500mL',
        route: 'IV bolus',
        indication: 'Hypotension and Septic Shock Resuscitation',
        callout: '500 mL Normal Saline bolus flowing freely via 20G cannula. Blood pressure responding.',
      },
      morphine: {
        id: 'morphine',
        name: 'Morphine',
        dose: '5mg',
        route: 'IV push',
        indication: 'Acute Severe Pleuritic Pain',
        callout: 'Morphine 5 milligrams IV administered slowly. Patient reports meaningful pain reduction.',
      },
      epinephrine: {
        id: 'epinephrine',
        name: 'Epinephrine',
        dose: '1mg',
        route: 'IV',
        indication: 'Anaphylaxis / Advanced Life Support',
        callout: 'Epinephrine 1:1000 administered. Monitoring telemetry rhythm and perfusion closely.',
      },
    };

    const med = medMap[medKey];
    if (!med) return;

    eng.current.room?.medTray?.markAdministered(medKey);

    if (medKey === 'fluids') {
      eng.current.stethAudio?.playIvFluidFlow();
    } else {
      eng.current.stethAudio?.playSyringeInjection();
    }

    const nurse = eng.current.room?.nurse;
    speakRole(med.callout, 'nurse', {
      onStart: () => nurse?.setSpeaking(true),
      onEnd: () => nurse?.setSpeaking(false),
    });

    patch({ caption: `eMAR Administered: ${med.name} ${med.dose} ${med.route} (${med.indication})` });

    if (eng.current.adapter?.active) {
      try {
        const canonicalMedMap = {
          ceftriaxone: 'iv-ceftriaxone',
          artesunate: 'artemether-lumefantrine',
          salbutamol: 'oxygen-15l',
          fluids: 'iv-nacl-500',
          morphine: 'iv-morphine',
          epinephrine: 'iv-hartmanns-1000',
        };
        const canonicalId = canonicalMedMap[med.id] || med.id;
        const res = await eng.current.adapter.prescribe(canonicalId, med.indication, med.dose, med.route);
        if (res?.state) syncState(res.state);
      } catch (err) {
        console.warn('Backend prescription error (continuing simulation):', err);
      }
    }

    if (medKey === 'fluids') {
      const curHr = parseInt(uiRef.current.vitals?.hr || '124', 10);
      const newHr = String(Math.max(88, curHr - 22));
      const newVitals = {
        ...uiRef.current.vitals,
        hr: newHr,
        'Heart rate': newHr,
        bp: '110/68',
        'Blood pressure': '110/68',
        bp_sys: '110',
        bp_dia: '68',
      };
      syncState({ vitals: newVitals, status: 'stabilizing' });
      eng.current.room?.monitor.draw(newVitals, 'stabilizing', uiRef.current.clockMin, uiRef.current.oxygenActive);
    } else if (medKey === 'morphine') {
      const curRr = parseInt(uiRef.current.vitals?.rr || '32', 10);
      const newRr = String(Math.max(18, curRr - 8));
      const newVitals = {
        ...uiRef.current.vitals,
        rr: newRr,
        'Respiratory rate': newRr,
      };
      syncState({ vitals: newVitals });
      eng.current.room?.patient.setBreathing(parseInt(newRr, 10));
    }
  }, [patch, syncState]);

  const handleProcedureComplete = useCallback(async (procKey, title) => {
    patch({ caption: `Procedure completed: ${title}. Documentation logged in clinical chart.` });

    if (eng.current.adapter?.active) {
      try {
        const procInterventionMap = {
          iv_cannulation: 'fluids',
          bvm_ventilation: 'oxygen',
          ecg_12_lead: 'monitoring',
        };
        const actionKey = procInterventionMap[procKey] || 'monitoring';
        const res = await eng.current.adapter.intervene(actionKey);
        if (res?.state) syncState(res.state);
      } catch { }
    }

    const currentRoom = eng.current.room;

    if (procKey === 'iv_cannulation') {
      const text = 'Doctor, 20G IV cannula is successfully secured in the right forearm, flushing smoothly with zero resistance. Line is patent for IV fluids and antibiotics.';
      patch({ caption: `Staff Nurse Amina: "${text}"` });
      speakRole(text, 'nurse', {
        onStart: () => currentRoom?.nurse?.setSpeaking?.(true),
        onEnd: () => currentRoom?.nurse?.setSpeaking?.(false),
      });
      currentRoom?.abcdeStation?.updateSurveyStatus(
        'circulation',
        'ASSESSED',
        '20G IV cannula patent in right arm. CRT 1.8s. Flushes smoothly.'
      );
    } else if (procKey === 'bvm_ventilation') {
      const text = 'Excellent BVM ventilation technique. Symmetrical bilateral chest rise confirmed. Oxygen saturation is recovering to 98% and respiratory rate is settling.';
      patch({ caption: `Dr. Eleanor Vance (Senior Consultant): "${text}"` });
      speakRole(text, 'consultant', {
        onStart: () => currentRoom?.consultant?.setSpeaking?.(true),
        onEnd: () => currentRoom?.consultant?.setSpeaking?.(false),
      });
      currentRoom?.abcdeStation?.updateSurveyStatus(
        'breathing',
        'ASSESSED',
        'BVM positive pressure delivered. SpO2 98%, RR 18/min, symmetric chest excursion.'
      );
      patch((u) => ({
        vitals: {
          ...u.vitals,
          spo2: '98',
          rr: '18',
        },
        statusLabel: 'STABILIZING',
      }));
      eng.current.stethAudio?.startTelemetryTone(
        parseInt(uiRef.current.vitals?.hr || '110', 10),
        98
      );
      currentRoom?.patient?.sitForward?.();
    } else if (procKey === 'ecg_12_lead') {
      const text = '12-lead precordial and limb electrodes are correctly applied. Clean diagnostic baseline trace acquired on the telemetry monitor.';
      patch({ caption: `Staff Nurse Amina: "${text}"` });
      speakRole(text, 'nurse', {
        onStart: () => currentRoom?.nurse?.setSpeaking?.(true),
        onEnd: () => currentRoom?.nurse?.setSpeaking?.(false),
      });
      currentRoom?.abcdeStation?.updateSurveyStatus(
        'disability',
        'ASSESSED',
        '12-Lead ECG verified: Sinus Tachycardia 124 bpm with P-pulmonale, no acute ST-elevation.'
      );
      setIsEcgOpen(true);
    }
  }, [patch]);

  const consultStaff = useCallback(async (role) => {
    const room = eng.current.room;
    if (role === 'nurse') {
      const nurse = room?.nurse;
      if (eng.current.adapter?.active) {
        try {
          const d = await eng.current.adapter.consultAgent('ai_nurse', 'What are the current vital signs, NEWS2 score, and bedside priorities?');
          patch({ caption: d.reply });
          if (d.state) syncState(d.state);
          speakRole(d.reply, 'nurse', {
            onStart: () => nurse?.setSpeaking(true),
            onEnd: () => nurse?.setSpeaking(false),
          });
        } catch {
          const text = 'Doctor, 20G IV access is secured in the right hand. NEWS2 is 11. High-flow oxygen mask and emergency medications are ready on the cart.';
          patch({ caption: `Staff Nurse Amina: "${text}"` });
          speakRole(text, 'nurse', {
            onStart: () => nurse?.setSpeaking(true),
            onEnd: () => nurse?.setSpeaking(false),
          });
        }
      } else {
        const text = 'Doctor, start the encounter to review live bedside telemetry and NEWS2 score.';
        patch({ caption: `Staff Nurse Amina: "${text}"` });
        speakRole(text, 'nurse', {
          onStart: () => nurse?.setSpeaking(true),
          onEnd: () => nurse?.setSpeaking(false),
        });
      }
    } else if (role === 'student') {
      const student = room?.studentPeer;
      if (eng.current.adapter?.active) {
        try {
          const d = await eng.current.adapter.consultAgent('ai_doctor', 'What differential diagnoses and investigations should we prioritize?');
          patch({ caption: d.reply });
          speakRole(d.reply, 'student', {
            onStart: () => student?.setSpeaking(true),
            onEnd: () => student?.setSpeaking(false),
          });
        } catch {
          const text = 'I have recorded baseline vitals. SpO2 is 88% on room air with severe tachypnoea. We should prioritize ABCDE stabilization.';
          patch({ caption: `Dr. David (Resident): "${text}"` });
          speakRole(text, 'student', {
            onStart: () => student?.setSpeaking(true),
            onEnd: () => student?.setSpeaking(false),
          });
        }
      } else {
        const text = 'Start the encounter and we can discuss the differential diagnosis and workup.';
        patch({ caption: `Dr. David (Resident): "${text}"` });
        speakRole(text, 'student', {
          onStart: () => student?.setSpeaking(true),
          onEnd: () => student?.setSpeaking(false),
        });
      }
    } else if (role === 'consultant') {
      const consultant = room?.consultant;
      if (eng.current.adapter?.active) {
        try {
          const d = await eng.current.adapter.consultAgent('ai_senior_doctor', 'Senior consultation: What is our escalation plan, critical risks, and definitive management?');
          patch({ caption: d.reply });
          speakRole(d.reply, 'consultant', {
            onStart: () => consultant?.setSpeaking(true),
            onEnd: () => consultant?.setSpeaking(false),
          });
        } catch {
          const text = 'Doctor, prioritize high-flow oxygen and fluid resuscitation. Obtain blood cultures before administering broad-spectrum IV antibiotics, and check venous lactate.';
          patch({ caption: `Dr. Eleanor Vance (Senior Consultant): "${text}"` });
          speakRole(text, 'consultant', {
            onStart: () => consultant?.setSpeaking(true),
            onEnd: () => consultant?.setSpeaking(false),
          });
        }
      } else {
        const text = 'Welcome to Acute Medical Bay 04. I am Dr. Eleanor Vance. Start the clinical encounter to begin your clinical assessment.';
        patch({ caption: `Dr. Eleanor Vance (Senior Consultant): "${text}"` });
        speakRole(text, 'consultant', {
          onStart: () => consultant?.setSpeaking(true),
          onEnd: () => consultant?.setSpeaking(false),
        });
      }
    }
  }, [patch, syncState]);

  const setPathology = useCallback((type) => {
    eng.current.room?.patient.setTraumaVisual(type);
    const labels = {
      respiratory: 'Simulated Pathology: Severe Pneumonia & Sepsis (RR 32, accessory muscle retractions, diaphoresis, cyanosis, RLL crackles).',
      trauma: 'Simulated Pathology: Major Road Trauma & Hemorrhagic Shock (Thoracic contusion, gaping bleeding laceration, SAM pelvic binder, shock pallor).',
      burn: 'Simulated Pathology: Thermal Flame Burns & Inhalation Injury (Partial/full-thickness burns, fluid blisters, perioral soot, stridor).',
      malaria: 'Simulated Pathology: Severe Malaria with Febrile Rigors (Temp 39.1°C, intense facial flushing, shivering tremors, scleral icterus).',
      vomit: 'Simulated Pathology: Acute Bilious Emesis (Bedside kidney dish containing yellow-green gastric fluid).',
    };
    patch({ caption: labels[type] || 'Pathology updated.' });
  }, [patch]);

  const startEncounter = useCallback(() => act(async () => {
    const existingSid = new URLSearchParams(location.search).get('session_id') || sessionStorage.getItem('bcsSessionId');
    let d;
    if (existingSid) {
      try {
        const snap = await eng.current.adapter.resume(existingSid);
        if (snap && snap.status === 'active') {
          d = {
            session_id: snap.session_id,
            case_id: snap.case_id || DEFAULT_CASE,
            opening: snap.dialogue?.[snap.dialogue.length - 1]?.content || snap.dialogue?.[0]?.content || 'Encounter resumed.',
            patient: snap.patient,
            state: snap.state,
          };
        }
      } catch {
        sessionStorage.removeItem('bcsSessionId');
      }
    }
    if (!d) {
      d = await eng.current.adapter.start(DEFAULT_CASE, vrAccountRef.current?.display_name || 'Clinician');
    }
    const curVitals = d.state?.vitals || d.patient?.vitals || null;
    const oxyOn = d.state?.done_interventions?.includes('oxygen') || false;
    eng.current.vitals = curVitals;
    patch({
      page: 'talk',
      vitals: curVitals,
      statusLabel: (d.state?.status || 'UNSTABLE').toUpperCase(),
      clockMin: d.state?.clock || 0.0,
      oxygenActive: oxyOn,
      pulseOxAttached: oxyOn,
      lastResult: null,
      lastFinding: null,
      report: null,
      management: [],
      differential: [],
      diagnosis: '',
      reasoning: '',
      caption: `Patient: ${d.opening}`,
    });

    // Step learner right to bedside (OSCE right examination stance)
    setCameraStance('bedside-right');

    eng.current.room?.patient.setOxygen(oxyOn);
    eng.current.room?.patient.setPulseOx(oxyOn);
    await eng.current.room?.patient.controller?.loadPatientAppearance(d.case_id || DEFAULT_CASE);
    if (d.patient?.phenotype && PATIENT_PHENOTYPES[d.patient.phenotype]) {
      changePhenotype(d.patient.phenotype);
    }
    // Set visual trauma & physical condition
    const caseLower = (d.case_id || DEFAULT_CASE).toLowerCase();
    if (caseLower.includes('burn')) {
      eng.current.room?.patient.setTraumaVisual('burn');
    } else if (caseLower.includes('trauma')) {
      eng.current.room?.patient.setTraumaVisual('trauma');
    } else if (caseLower.includes('malaria')) {
      eng.current.room?.patient.setTraumaVisual('malaria');
    } else {
      eng.current.room?.patient.setTraumaVisual('respiratory');
    }
    eng.current.room?.patient.setBreathing(parseInt(curVitals?.rr || '32', 10));
    eng.current.room?.patient.controller?.syncFromPhysiologyState({
      ...(d.state || {}),
      case_id: d.case_id || DEFAULT_CASE,
      vitals: curVitals,
      oxygenActive: oxyOn,
    });
    eng.current.room?.monitor.draw(curVitals, (d.state?.status || 'UNSTABLE').toUpperCase(), d.state?.clock || 0.0, oxyOn);

    // Start authentic hospital ward soundscape & telemetry pulse monitor
    eng.current.stethAudio?.startWardAmbience(uiRef.current.department);
    if (uiRef.current.telemetrySound) {
      const hr = parseInt(d.patient?.vitals?.hr || '124', 10);
      const spo2 = parseInt(d.patient?.vitals?.spo2 || '88', 10);
      eng.current.stethAudio?.startTelemetryTone(hr, spo2);
    }
    eng.current.room?.patient.setTalking(true);
    await eng.current.voice.respond(d.opening, uiRef.current.phenotype);
    eng.current.room?.patient.setTalking(false);
  }, () => startEncounter()), [act, patch, setCameraStance, changePhenotype]);

  const order = useCallback((id) => act(async () => {
    const r = await eng.current.adapter.order(id, INDICATIONS[uiRef.current.indication]);
    patch({ lastResult: r, caption: `Result: ${r.name} — ${r.result}` });
    if (id === 'blood-gas') {
      setIsAbgOpen(true);
    }
    try {
      const st = await eng.current.adapter.getState();
      syncState(st);
    } catch { /* ignore non-blocking sync */ }
  }, () => order(id)), [act, patch, syncState]);

  const finish = useCallback(() => act(async () => {
    const u = uiRef.current;
    const report = await eng.current.adapter.finish({
      differential: u.differential,
      final_diagnosis: u.diagnosis,
      management: u.management,
      reflection: u.reasoning,
    });
    patch({ report, page: 'report', caption: 'Encounter submitted. Review formative feedback below.' });
  }, () => finish()), [act, patch]);

  const exitVR = useCallback(() => {
    endWebXRSession(eng.current.renderer);
  }, []);

  // Stage transcribed speech for WP3 clinical correction + mandatory student approval (NEVER auto-submit!)
  const queueDictationForApproval = useCallback(async (target, rawTranscript) => {
    const clean = String(rawTranscript || '').trim();
    if (!clean) return;
    let corrected = {
      originalTranscript: clean,
      correctedTranscript: clean,
      materialChanges: [],
      uncertainTerms: [],
    };
    try {
      corrected = await requestClinicalCorrection({
        rawTranscript: clean,
        language: vrDictationLang,
        clinicalContext: target === 'ask' ? 'patient_question' : target,
        mode: 'practice',
        sessionId: eng.current.adapter?.sessionId || null,
      });
    } catch {
      // Preserve raw transcript safely for manual review
    }
    setPendingDictation({
      target,
      originalTranscript: corrected.originalTranscript,
      editedTranscript: corrected.correctedTranscript,
      materialChanges: corrected.materialChanges || [],
      uncertainTerms: corrected.uncertainTerms || [],
      language: vrDictationLang,
    });
    patch({ caption: `Review dictated transcript before submitting (${target}).` });
    eng.current.voice?.idle?.();
  }, [patch, vrDictationLang]);

  const queueDictationRef = useRef(queueDictationForApproval);
  queueDictationRef.current = queueDictationForApproval;

  // Voice toggle (long-form capture -> mandatory approval gate)
  const voiceToggle = useCallback(async (target = 'ask') => {
    const v = eng.current.voice;
    if (v.state === 'listening') {
      const t = await v.end();
      if (t) await queueDictationRef.current(target, t);
      else if (v.state === 'listening') v.idle();
      return;
    }
    eng.current.target = target;
    await v.begin();
  }, []); // eslint-disable-line

  async function handleSpeech(target, t) {
    if (target === 'ask') {
      const lower = t.toLowerCase();
      if (lower.includes('breath') || lower.includes('inhale')) return commandPatient('breathe');
      if (lower.includes('ah') || lower.includes('mouth') || lower.includes('throat')) return commandPatient('ah');
      if (lower.includes('turn') && lower.includes('head')) return commandPatient('turn_head');
      if (lower.includes('sit') && lower.includes('forward')) return commandPatient('sit_forward');
      if (lower.includes('lie') || lower.includes('rest') || lower.includes('back')) return commandPatient('lie_back');
      if (lower.includes('squeeze') || lower.includes('grip')) return commandPatient('squeeze');
      if (lower.includes('crt') || lower.includes('refill')) return commandPatient('crt');
      return askPatient(t);
    }
    if (target === 'differential') patch({ differential: t.split(/,| and /i).map((x) => x.trim()).filter(Boolean) });
    if (target === 'diagnosis') patch({ diagnosis: t });
    if (target === 'reasoning') patch({ reasoning: t });
    if (target.startsWith('sbar:')) {
      const key = target.slice(5);
      patch((u) => ({ sbar: { ...u.sbar, [key]: t }, caption: `SBAR ${key.toUpperCase()}: ${t}` }));
    }
    eng.current.voice.idle();
  }

  const submitText = () => {
    const t = text.trim();
    if (!t || !uiRef.current.page || uiRef.current.page === 'start') return;
    setText('');
    const lower = t.toLowerCase();
    if (lower.includes('breath') || lower.includes('inhale')) {
      return commandPatient('breathe');
    }
    if (lower.includes('ah') || lower.includes('mouth') || lower.includes('throat')) {
      return commandPatient('ah');
    }
    if (lower.includes('turn') && lower.includes('head')) {
      return commandPatient('turn_head');
    }
    if (lower.includes('sit') && lower.includes('forward')) {
      return commandPatient('sit_forward');
    }
    if (lower.includes('lie') || lower.includes('rest') || lower.includes('back')) {
      return commandPatient('lie_back');
    }
    if (lower.includes('squeeze') || lower.includes('grip') || lower.includes('hand')) {
      return commandPatient('squeeze');
    }
    if (lower.includes('crt') || lower.includes('refill')) {
      return commandPatient('crt');
    }
    askPatient(t);
  };

  // Button dispatcher
  const onButton = useCallback((id) => {
    const u = uiRef.current;
    if (id === 'start') return startEncounter();
    if (id === 'exit') return exitVR();
    if (id === 'toggle_monitor') {
      if (eng.current.panel?.mesh) {
        eng.current.panel.mesh.visible = !eng.current.panel.mesh.visible;
        patch({ caption: eng.current.panel.mesh.visible ? 'Chart Monitor visible.' : 'Chart Monitor minimized. Tap B/Y on controller or click cart to reopen.' });
      }
      return;
    }
    if (id === 'tool:defib') { setIsDefibOpen(true); return; }
    if (id === 'tool:abg') { setIsAbgOpen(true); return; }
    if (id === 'tool:ecg') { setIsEcgOpen(true); return; }
    if (id === 'tool:sbar') { setIsSbarOpen(true); return; }
    if (id === 'open:procedure' || id === 'tool:mayo_stand') {
      setActiveProcedureKey('iv_cannulation');
      setIsProcedureOpen(true);
      return;
    }
    if (NAV.some(([n]) => n === id)) {
      patch({ page: id });
      if (id === 'obs' || id === 'exam') eng.current.room?.monitor.draw(eng.current.vitals, u.statusLabel, u.clockMin, u.oxygenActive);
      return;
    }
    if (id === 'talk-btn') return voiceToggle('ask');
    if (id.startsWith('q:')) return askPatient(QUICK[+id.slice(2)][1]);
    if (id.startsWith('exam:')) return examinePatient(id.slice(5));
    if (id.startsWith('cmd:')) return commandPatient(id.slice(4));
    if (id.startsWith('stance:')) return setCameraStance(id.slice(7));
    if (id.startsWith('treat:')) return intervenePatient(id.slice(6));
    if (id.startsWith('abcde:')) return performAbcdeAssessment(id.slice(6));
    if (id.startsWith('med:')) return administerMedication(id.slice(4));
    if (id.startsWith('staff:')) return consultStaff(id.slice(6));
    if (id.startsWith('pheno:')) return changePhenotype(id.slice(6));
    if (id.startsWith('t:')) return order(id.slice(2));
    if (id === 'ind') return patch({ indication: (u.indication + 1) % INDICATIONS.length });
    if (id.startsWith('dict:')) return voiceToggle(id.slice(5));
    if (id.startsWith('m:')) {
      const m = VR_MANAGEMENT[+id.slice(2)];
      return patch({ management: u.management.includes(m) ? u.management.filter((x) => x !== m) : [...u.management, m] });
    }
    if (id === 'finish') return finish();
    if (id === 'restart') {
      eng.current.adapter.reset();
      setCameraStance('foot-of-bed');
      patch({
        page: 'start',
        report: null,
        caption: 'Start the encounter to enter the virtual consultation room.',
        oxygenActive: false,
        pulseOxAttached: false,
        lastFinding: null,
        lastResult: null,
        sbar: { situation: '', background: '', assessment: '', recommendation: '' },
      });
      eng.current.room?.monitor.draw(null);
      eng.current.room?.patient.setOxygen(false);
      eng.current.room?.patient.setPulseOx(false);
      eng.current.room?.patient.setBreathing(32);
    }
  }, [startEncounter, exitVR, voiceToggle, askPatient, examinePatient, commandPatient, setCameraStance, intervenePatient, performAbcdeAssessment, administerMedication, consultStaff, changePhenotype, order, finish, patch]);

  // Auth & Role Verification for 3D / WebXR Hospital Bay
  useEffect(() => {
    sessionStorage.removeItem('bcsPilotToken');
    sessionStorage.removeItem('bcsEducatorToken');
    sessionStorage.removeItem('bcsAdminToken');
    const adapter = new ClinicalAdapter();
    adapter.getCurrentUser().then((user) => {
      if (user) {
        sessionStorage.setItem('bcsAccount', JSON.stringify(user));
        setVrAccount(user);
      } else {
        setVrAccount(null);
      }
      setVrAuthChecking(false);
    });
  }, []);

  // One-time WebXR and Three.js initialization
  useEffect(() => {
    if (!vrAccount || !canLaunchVr(vrAccount) || !mountRef.current) return;
    eng.current.adapter = new ClinicalAdapter();
    eng.current.stethAudio = new StethoscopeAudio();
    eng.current.voice = new VoiceController({
      onState: (s, detail) => patch((u) => ({ voice: s, error: s === 'error' ? detail : (s === 'listening' ? '' : u.error) })),
      transcribe: (blob) => transcribeViaServer(blob, ((t) => (t ? { Authorization: `Bearer ${t}` } : {}))(sessionStorage.getItem('bcsAccessToken'))),
    });

    probeWebXRSupport(navigator, window).then((info) => setXr(info));

    const el = mountRef.current;
    let renderer;
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: 'high-performance' });
    } catch (e) {
      console.warn('WebGLRenderer unavailable in environment:', e);
      setWebglUnavailable(true);
      patch({
        error: '3D WebGL rendering is not supported on this device/browser. Use the 2D Web Chart to complete the clinical encounter.',
      });
      const dummyCanvas = document.createElement('canvas');
      dummyCanvas.setAttribute('data-testid', 'vr-canvas-element');
      dummyCanvas.width = el.clientWidth || 800;
      dummyCanvas.height = el.clientHeight || 600;
      el.appendChild(dummyCanvas);
      return;
    }
    const gl = renderer.getContext?.();
    const debugInfo = gl?.getExtension?.('WEBGL_debug_renderer_info');
    const rendererInfoStr = debugInfo ? String(gl.getParameter(debugInfo.UNMASKED_RENDERER_WEBGL) || '') : '';
    const isSoftwareWebGL =
      !rendererInfoStr ||
      /swiftshader|llvmpipe|software|mesa offscreen|microsoft basic render|warp/i.test(rendererInfoStr);
    const isAutomatedHeadless = Boolean(typeof navigator !== 'undefined' && navigator.webdriver);
    const prefersReducedMotion = Boolean(window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches);
    const lowOverheadMode = isSoftwareWebGL || isAutomatedHeadless || prefersReducedMotion;

    renderer.setPixelRatio(lowOverheadMode ? 1 : Math.min(devicePixelRatio, 2));
    renderer.setSize(el.clientWidth, el.clientHeight);
    renderer.xr.enabled = true;
    renderer.xr.setFoveation?.(1);

    // Photorealistic PBR Tone Mapping & Soft Directional Shadow Mapping on hardware GPUs
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.05;
    renderer.shadowMap.enabled = !lowOverheadMode;
    if (!lowOverheadMode) {
      renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    }

    el.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    scene.background = new THREE.Color(0x0c1421);

    // Image-Based Lighting (IBL) via RoomEnvironment on hardware GPUs; skipped on software WebGL
    // renderers (e.g. SwiftShader/headless CI) so PBR shader precomputation never freezes the UI thread.
    let pmremGenerator = null;
    let envRenderTarget = null;
    if (!lowOverheadMode) {
      pmremGenerator = new THREE.PMREMGenerator(renderer);
      pmremGenerator.compileEquirectangularShader();
      envRenderTarget = pmremGenerator.fromScene(new RoomEnvironment(), 0.04);
      scene.environment = envRenderTarget.texture;
    }

    const rig = new THREE.Group();
    scene.add(rig);

    const camera = new THREE.PerspectiveCamera(50, el.clientWidth / el.clientHeight, 0.05, 30);
    // Initial camera position (Natural eye-level Bedside Right OSCE position)
    camera.position.set(0.82, 1.56, -0.58);
    rig.add(camera);

    // Desktop Free-Look Orbit Controls (Clamped safely inside the clinical bay walls & ceiling)
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.dampingFactor = 0.08;
    controls.minDistance = 0.42;
    controls.maxDistance = 2.65;
    controls.minPolarAngle = 0.42;
    controls.maxPolarAngle = Math.PI / 2 - 0.04; // Prevent camera sinking beneath floor
    controls.target.set(0.0, 1.32, -1.32);
    controls.update();

    const initialDept = uiRef.current.department || 'resus';
    const room = buildRoom(uiRef.current.phenotype || 'black-male', initialDept);
    scene.add(room.root);

    // Auto-discover any user-installed photorealistic GLBs in /models/manifest.json (zero 404s when empty)
    room.loadManifestAvatars?.(DEFAULT_CASE).then((info) => {
      if (info?.isRiggedGlbAsset) {
        setAvatarMode('glb');
        setAvatarLabel('Rigged GLB Human');
      }
    });

    // In-world UI Panel placed neatly to the clinician's right without obstructing patient face
    const panel = new Panel(1024, 768, 0.92);
    panel.mesh.position.set(1.32, 1.34, -1.28);
    panel.mesh.rotation.y = -0.88;
    scene.add(panel.mesh);

    const hasBenchmarkParam = new URLSearchParams(location.search).has('benchmark');
    const profiler = new VrProfiler(renderer);
    profiler.toggleVisibility(hasBenchmarkParam);
    scene.add(profiler.mesh);
    eng.current.profiler = profiler;

    Object.assign(eng.current, { renderer, room, panel, scene, camera, rig, controls });

    const ray = new THREE.Raycaster();
    const tmpM = new THREE.Matrix4();

    // Raycast hit handler: checks panel first, then 3D interactable clinical equipment & landmarks
    const handlePointerAction = (origin, dir) => {
      ray.set(origin, dir);
      const panelHits = panel?.screenMesh ? ray.intersectObject(panel.screenMesh, false) : ray.intersectObject(panel.mesh, true);
      if (panelHits.length > 0) {
        const btn = panel.hit(panelHits[0].uv);
        if (btn) { onRef.current(btn.id); return; }
      }
      const currentRoom = eng.current.room || room;
      const objHits = ray.intersectObjects(currentRoom.interactables, true);
      if (objHits.length > 0) {
        let hitObj = objHits[0].object;
        while (hitObj && !hitObj.userData?.action && hitObj.parent) {
          hitObj = hitObj.parent;
        }
        if (hitObj && hitObj.userData?.action) {
          const actKey = hitObj.userData.action;
          if (actKey === 'sanitize') {
            patch({ caption: 'Infection prevention: Hand hygiene performed with alcohol rub.' });
          } else if (actKey === 'tool:stethoscope') {
            patch({ page: 'exam', caption: 'Stethoscope active: Click an auscultation zone on chest or back.' });
          } else if (actKey === 'open:ehr') {
            patch({ page: 'ehr', caption: 'EHR Chart opened: Review observations, eMAR and SBAR handover.' });
            setIsSbarOpen(true);
          } else if (actKey === 'oxygen' || actKey === 'tool:oxygen') {
            interveneRef.current('oxygen');
            eng.current.stethAudio?.startOxygenFlow();
          } else if (actKey.startsWith('auscultate:') || actKey.startsWith('inspect:') || actKey.startsWith('measure:') || actKey.startsWith('palpate:') || actKey.startsWith('test:')) {
            examineRef.current(actKey);
          } else if (actKey.startsWith('abcde:')) {
            performAbcdeRef.current(actKey.slice(6));
          } else if (actKey.startsWith('med:')) {
            administerMedRef.current(actKey.slice(4));
          } else if (actKey === 'staff:nurse') {
            consultStaffRef.current('nurse');
          } else if (actKey === 'staff:student') {
            consultStaffRef.current('student');
          } else if (actKey === 'staff:consultant') {
            consultStaffRef.current('consultant');
          } else if (actKey === 'tool:defib') {
            patch({ caption: 'Crash Cart: Biphasic defibrillator active. Defibrillator & ALS console opened.' });
            setIsDefibOpen(true);
          } else if (actKey === 'tool:ventilator') {
            patch({ caption: 'Mechanical Ventilator: SIMV-PC mode active. FiO2 60%, PEEP 8 cmH2O, Ppeak 24 cmH2O. Dual-limb circuit connected.' });
          } else if (actKey === 'tool:ultrasound') {
            patch({ caption: 'Bedside eFAST Ultrasound: Subxiphoid pericardial view clear, no hemopericardium. Morrison’s pouch and splenorenal recess clear without free fluid.' });
          } else if (actKey === 'tool:ctg') {
            patch({ caption: 'Cardiotocography (CTG): Baseline FHR 140 bpm, moderate variability (10-15 bpm), reassuring accelerations present, no decelerations. Tocography 3 contractions / 10 min.' });
          } else if (actKey === 'tool:pacs') {
            patch({ caption: 'PACS Diagnostic Station: Diagnostic Chest X-ray & Axial CT loaded. Right lower lobe dense alveolar consolidation with patent air bronchograms. No pneumothorax.' });
          } else if (actKey === 'tool:wall_diagnostic') {
            patch({ caption: 'Wall Diagnostic Center: Welch Allyn coaxial ophthalmoscope and macroview otoscope charged and ready for fundoscopy and otoscopy.' });
          } else if (actKey === 'tool:mayo_stand') {
            patch({ caption: 'Mayo Surgical Stand: Access sterile vascular, airway, and diagnostic procedure kits.' });
            setActiveProcedureKey('iv_cannulation');
            setIsProcedureOpen(true);
          } else if (actKey === 'procedure:iv_cannulation') {
            patch({ caption: 'Procedural Kit: 20G IV Cannulation selected.' });
            setActiveProcedureKey('iv_cannulation');
            setIsProcedureOpen(true);
          } else if (actKey === 'procedure:bvm_ventilation') {
            patch({ caption: 'Procedural Kit: Bag-Valve-Mask (BVM) Resuscitator selected.' });
            setActiveProcedureKey('bvm_ventilation');
            setIsProcedureOpen(true);
          } else if (actKey === 'procedure:ecg_12_lead') {
            patch({ caption: 'Procedural Kit: 12-Lead Diagnostic ECG Electrode Placement selected.' });
            setActiveProcedureKey('ecg_12_lead');
            setIsProcedureOpen(true);
          } else if (actKey === 'tool:infant_warmer') {
            patch({ caption: 'Neonatal Radiant Warmer: Overhead quartz heating unit set to 36.5°C servo-control. Resuscitation neopuff T-piece and suction primed.' });
          } else if (actKey === 'dial:oxygen') {
            interveneRef.current('oxygen');
            eng.current.stethAudio?.startOxygenFlow();
            patch({ caption: 'Wall Oxygen Flowmeter: Dialed high-flow O2 to 15 L/min via Non-Rebreather Mask.' });
          } else if (actKey === 'bed:toggle_elevation') {
            const currentRoom = eng.current.room || room;
            const isUp = currentRoom.backPlatform && currentRoom.backPlatform.rotation.x > 0.3;
            if (isUp) {
              if (currentRoom.backPlatform) currentRoom.backPlatform.rotation.x = 0.14;
              currentRoom.patient?.lieBack();
              patch({ caption: 'Electric Bed Handset: Backrest reclined to semi-recumbent posture (30°).' });
            } else {
              if (currentRoom.backPlatform) currentRoom.backPlatform.rotation.x = 0.62;
              currentRoom.patient?.sitForward();
              patch({ caption: 'Electric Bed Handset: Fowler backrest elevated to 65° upright to ease respiratory effort.' });
            }
          } else if (actKey === 'bed:side_rails') {
            patch({ caption: 'Patient Safety: Hospital bed safety side rails verified and locked.' });
          } else if (actKey === 'treat:fluids') {
            patch({ caption: 'Fluid Resuscitation: IV 500 mL 0.9% Normal Saline fluid bolus initiated via 20G cannula.' });
            try { interveneRef.current('fluids'); } catch { }
          }
        }
      }
    };

    // VR Controllers & Physical Styling
    for (let i = 0; i < 2; i++) {
      const c = renderer.xr.getController(i); rig.add(c);

      const controllerG = new THREE.Group();
      // Ergonomic medical controller stylus handle
      const handleM = new THREE.MeshStandardMaterial({ color: 0x334155, roughness: 0.3, metalness: 0.8 });
      const handle = new THREE.Mesh(new THREE.CylinderGeometry(0.014, 0.018, 0.12, 16), handleM);
      handle.rotation.x = -Math.PI / 4;
      handle.position.set(0, -0.02, 0.03);
      controllerG.add(handle);

      // Glowing laser pointer line
      const lineGeom = new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(0, 0, 0), new THREE.Vector3(0, 0, -2.5)]);
      const lineMat = new THREE.LineBasicMaterial({ color: 0x38bdf8, transparent: true, opacity: 0.8 });
      const line = new THREE.Line(lineGeom, lineMat);
      controllerG.add(line);

      // Glowing target reticle at tip
      const reticleM = new THREE.MeshBasicMaterial({ color: 0x38bdf8 });
      const reticle = new THREE.Mesh(new THREE.SphereGeometry(0.018, 12, 12), reticleM);
      reticle.position.set(0, 0, -2.5);
      controllerG.add(reticle);

      c.add(controllerG);

      c.addEventListener('selectstart', () => {
        tmpM.identity().extractRotation(c.matrixWorld);
        const origin = new THREE.Vector3().setFromMatrixPosition(c.matrixWorld);
        const dir = new THREE.Vector3(0, 0, -1).applyMatrix4(tmpM);
        handlePointerAction(origin, dir);
        triggerHapticPulse(0.5, 30);
      });

      c.addEventListener('squeezestart', () => {
        if (uiRef.current.page !== 'start') {
          eng.current.target = 'ask';
          eng.current.voice.begin();
        }
      });
      c.addEventListener('squeezeend', async () => {
        const t = await eng.current.voice.end();
        if (t) queueDictationRef.current('ask', t);
      });
    }

    // WebXR Bare-Hand Tracking (Meta Quest Controller-Free Interaction)
    const handFactory = new XRHandModelFactory();
    const xrHands = [];
    for (let i = 0; i < 2; i++) {
      const hand = renderer.xr.getHand(i);
      rig.add(hand);
      const handModel = handFactory.createHandModel(hand, 'boxes');
      hand.add(handModel);

      // Tactile luminous fingertip marker for bare-hand touch & palpation
      const tipGeo = new THREE.SphereGeometry(0.009, 12, 12);
      const tipMat = new THREE.MeshStandardMaterial({
        color: 0x38bdf8,
        emissive: 0x0284c7,
        emissiveIntensity: 0.7,
        roughness: 0.2,
        metalness: 0.5,
        transparent: true,
        opacity: 0.85,
      });
      const tipMesh = new THREE.Mesh(tipGeo, tipMat);
      tipMesh.visible = false;
      rig.add(tipMesh);

      hand.addEventListener('pinchstart', () => {
        const origin = new THREE.Vector3();
        tipMesh.getWorldPosition(origin);
        const dir = new THREE.Vector3();
        camera.getWorldDirection(dir);
        handlePointerAction(origin, dir);
        triggerHapticPulse(0.6, 35);
      });

      xrHands.push({
        hand,
        handModel,
        tipMesh,
        index: i,
        isPinching: false,
        lastPinchTime: 0,
        lastTouchTime: 0,
      });
    }

    renderer.xr.addEventListener('sessionstart', () => {
      controls.enabled = false;
      rig.position.set(0.72, 0, -0.95);
      rig.rotation.set(0, 0, 0);
      camera.position.set(0, 0, 0);
      patch({ inVR: true, caption: 'Inside 3D Room. Left Thumbstick: Walk · Right Thumbstick: Turn · Button B/Y: Hide Chart' });
      // If user enters VR while on start page, auto-launch clinical scenario immediately
      if (uiRef.current.page === 'start') {
        startEncounter();
      }
    });
    renderer.xr.addEventListener('sessionend', () => {
      controls.enabled = true;
      rig.position.set(0, 0, 0);
      rig.rotation.set(0, 0, 0);
      camera.position.set(0.82, 1.56, -0.58);
      controls.target.set(0.0, 1.32, -1.32);
      controls.update();
      eng.current.voice.cancelSpeech();
      eng.current.stethAudio?.stop();
      patch({ inVR: false, caption: 'Returned to desktop browser mode.' });
    });

    let downPos = { x: 0, y: 0 };
    const onMouseDown = (ev) => {
      downPos = { x: ev.clientX, y: ev.clientY };
    };

    const onClick = (ev) => {
      const dx = ev.clientX - downPos.x;
      const dy = ev.clientY - downPos.y;
      if (Math.hypot(dx, dy) > 8) return; // User was dragging the camera to look around

      const r = renderer.domElement.getBoundingClientRect();
      const m = new THREE.Vector2(
        ((ev.clientX - r.left) / r.width) * 2 - 1,
        -((ev.clientY - r.top) / r.height) * 2 + 1
      );
      ray.setFromCamera(m, camera);
      handlePointerAction(ray.ray.origin, ray.ray.direction);
    };

    renderer.domElement.addEventListener('mousedown', onMouseDown);
    renderer.domElement.addEventListener('click', onClick);

    const onResize = () => {
      if (renderer.xr.isPresenting) return;
      renderer.setSize(el.clientWidth, el.clientHeight);
      camera.aspect = el.clientWidth / el.clientHeight;
      camera.updateProjectionMatrix();
    };
    addEventListener('resize', onResize);

    // WebXR Thumbstick Locomotion & Snap Turning
    let lastSnapTurnTime = 0;
    const SNAP_TURN_ANGLE = Math.PI / 6; // 30 degrees
    const SNAP_TURN_COOLDOWN = 250; // ms
    const WALK_SPEED = 1.6; // meters/sec

    const updateXRLocomotion = (delta) => {
      if (!renderer.xr.isPresenting) return;
      const session = renderer.xr.getSession();
      if (!session) return;

      const now = performance.now();
      const inputSources = session.inputSources;
      if (!inputSources) return;

      for (const source of inputSources) {
        if (!source.gamepad) continue;
        const axes = source.gamepad.axes;
        const handedness = source.handedness;

        const stickX = Math.abs(axes[2] || 0) > 0.15 ? axes[2] : (axes.length >= 2 && Math.abs(axes[0] || 0) > 0.15 ? axes[0] : 0);
        const stickY = Math.abs(axes[3] || 0) > 0.15 ? axes[3] : (axes.length >= 2 && Math.abs(axes[1] || 0) > 0.15 ? axes[1] : 0);

        // Left Controller: Smooth Walking & Strafing
        if (handedness === 'left') {
          if (Math.hypot(stickX, stickY) > 0.15) {
            const forward = new THREE.Vector3();
            camera.getWorldDirection(forward);
            forward.y = 0;
            forward.normalize();

            const right = new THREE.Vector3();
            right.crossVectors(camera.up, forward).negate();
            right.y = 0;
            right.normalize();

            const moveDir = new THREE.Vector3();
            moveDir.addScaledVector(forward, -stickY);
            moveDir.addScaledVector(right, stickX);
            moveDir.normalize();

            rig.position.addScaledVector(moveDir, WALK_SPEED * delta);
            // Keep learner inside clinical bay [-2.7, 2.7]
            rig.position.x = Math.max(-2.7, Math.min(2.7, rig.position.x));
            rig.position.z = Math.max(-2.7, Math.min(2.7, rig.position.z));
          }
        }

        // Right Controller: Snap Turning
        if (handedness === 'right') {
          if (Math.abs(stickX) > 0.65 && now - lastSnapTurnTime > SNAP_TURN_COOLDOWN) {
            const turnAngleDeg = accessibilitySettingsRef.current?.snapTurnAngle || 45;
            const turnAngleRad = (turnAngleDeg * Math.PI) / 180;
            const turnDirection = stickX > 0 ? -1 : 1;
            rig.rotation.y += turnDirection * turnAngleRad;
            lastSnapTurnTime = now;
            triggerHapticPulse(0.35, 20);
          }
        }

        // Secondary buttons ('B' / 'Y') = Toggle Chart Monitor visibility
        const buttons = source.gamepad.buttons;
        if (buttons && buttons.length > 4) {
          const toggleBtn = buttons[5] || buttons[4];
          if (toggleBtn && toggleBtn.pressed && !source.userData?.togglePressed) {
            source.userData = { ...source.userData, togglePressed: true };
            if (panel?.mesh) {
              panel.mesh.visible = !panel.mesh.visible;
              patch({ caption: panel.mesh.visible ? 'Chart Monitor visible.' : 'Chart Monitor minimized. Tap B or Y on controller to reopen.' });
              triggerHapticPulse(0.5, 30);
            }
          } else if (toggleBtn && !toggleBtn.pressed && source.userData?.togglePressed) {
            source.userData.togglePressed = false;
          }
        }
      }
    };

    const clock = new THREE.Clock();
    let lastLowOverheadRenderMs = 0;
    renderer.setAnimationLoop(() => {
      if (!renderer.xr.isPresenting) {
        if (document.hidden) return;
        if (lowOverheadMode) {
          const nowMs = performance.now();
          if (lastLowOverheadRenderMs && nowMs - lastLowOverheadRenderMs < 250) return;
          lastLowOverheadRenderMs = nowMs;
        }
      }
      const delta = Math.min(clock.getDelta(), 0.1);
      const t = clock.getElapsedTime();
      if (!renderer.xr.isPresenting) {
        controls.update();
        // Keep desktop orbit camera strictly enclosed inside hospital bay walls & acoustic ceiling
        camera.position.x = Math.max(-2.65, Math.min(2.65, camera.position.x));
        camera.position.y = Math.max(0.95, Math.min(2.58, camera.position.y));
        camera.position.z = Math.max(-2.65, Math.min(2.65, camera.position.z));
        controls.target.x = Math.max(-2.0, Math.min(2.0, controls.target.x));
        controls.target.y = Math.max(0.72, Math.min(2.10, controls.target.y));
        controls.target.z = Math.max(-2.4, Math.min(2.0, controls.target.z));
      } else {
        updateXRLocomotion(delta);
      }

      // Continuous HRTF Spatial Audio Listener updates (tracks head position & rotation in real time)
      eng.current.stethAudio?.updateListener(camera);

      // WebXR Bare-Hand Tracking & Tactile Touch Loop
      if (renderer.xr.isPresenting) {
        for (const h of xrHands) {
          const indexTip = h.hand.joints ? h.hand.joints['index-finger-tip'] : null;
          const thumbTip = h.hand.joints ? h.hand.joints['thumb-tip'] : null;

          if (indexTip && indexTip.position) {
            const tipWorldPos = new THREE.Vector3();
            indexTip.getWorldPosition(tipWorldPos);
            h.tipMesh.position.copy(tipWorldPos);
            h.tipMesh.visible = true;

            // Direct Tactile Pinch Selection (< 2.2 cm)
            if (thumbTip && thumbTip.position) {
              const thumbWorldPos = new THREE.Vector3();
              thumbTip.getWorldPosition(thumbWorldPos);
              const pinchDist = tipWorldPos.distanceTo(thumbWorldPos);
              const now = performance.now();

              if (pinchDist < 0.022) {
                if (!h.isPinching && now - h.lastPinchTime > 300) {
                  h.isPinching = true;
                  h.lastPinchTime = now;
                  h.tipMesh.material.emissive.setHex(0x22c55e);
                  triggerHapticPulse(0.6, 35);

                  const indexKnuckle = h.hand.joints['index-finger-phalanx-proximal'] || h.hand.joints['wrist'];
                  const rayDir = new THREE.Vector3();
                  if (indexKnuckle) {
                    const knucklePos = new THREE.Vector3();
                    indexKnuckle.getWorldPosition(knucklePos);
                    rayDir.subVectors(tipWorldPos, knucklePos).normalize();
                  } else {
                    camera.getWorldDirection(rayDir);
                  }
                  handlePointerAction(tipWorldPos, rayDir);
                }
              } else if (pinchDist > 0.035) {
                if (h.isPinching) {
                  h.isPinching = false;
                  h.tipMesh.material.emissive.setHex(0x0284c7);
                }
              }
            }

            // Direct Tactile Proximity Touch with 3D Clinical Equipment (< 6.5 cm)
            const now = performance.now();
            if (now - h.lastTouchTime > 400) {
              const currentRoom = eng.current.room || room;
              const candidates = currentRoom.interactables || [];
              for (const target of candidates) {
                if (!target || !target.position) continue;
                const targetWorldPos = new THREE.Vector3();
                target.getWorldPosition(targetWorldPos);
                if (tipWorldPos.distanceTo(targetWorldPos) < 0.065) {
                  h.lastTouchTime = now;
                  triggerHapticPulse(0.5, 25);
                  h.tipMesh.material.emissive.setHex(0xeab308);
                  setTimeout(() => {
                    if (h.tipMesh) h.tipMesh.material.emissive.setHex(0x0284c7);
                  }, 200);
                  const dummyDir = new THREE.Vector3(0, -1, 0);
                  handlePointerAction(tipWorldPos, dummyDir);
                  break;
                }
              }
            }
          } else {
            h.tipMesh.visible = false;
          }
        }
      }

      const activeRoom = eng.current.room || room;
      if (activeRoom.patient.controller?.update) {
        activeRoom.patient.controller.update(delta, t);
      } else {
        activeRoom.patient.update(t);
      }
      if (activeRoom.update) activeRoom.update(delta, camera.position);
      if (eng.current.profiler) eng.current.profiler.update();
      renderer.render(scene, camera);
    });

    return () => {
      if (activeGlbBlobUrlRef.current) {
        URL.revokeObjectURL(activeGlbBlobUrlRef.current);
        activeGlbBlobUrlRef.current = null;
      }
      renderer.setAnimationLoop(null);
      renderer.xr.getSession()?.end();
      controls.dispose();
      eng.current.voice.cancelSpeech();
      eng.current.stethAudio?.stop();
      renderer.domElement.removeEventListener('mousedown', onMouseDown);
      renderer.domElement.removeEventListener('click', onClick);
      removeEventListener('resize', onResize);
      scene.traverse((obj) => {
        if (obj.geometry && typeof obj.geometry.dispose === 'function') {
          obj.geometry.dispose();
        }
        if (obj.material) {
          const mats = Array.isArray(obj.material) ? obj.material : [obj.material];
          for (const mat of mats) {
            if (mat && typeof mat.dispose === 'function') mat.dispose();
          }
        }
      });
      if (envRenderTarget) envRenderTarget.dispose();
      if (pmremGenerator) pmremGenerator.dispose();
      scene.environment = null;
      renderer.dispose();
      if (renderer.domElement.parentNode === el) {
        el.removeChild(renderer.domElement);
      }
    };
  }, [vrAccount?.user_id]); // eslint-disable-line

  const onRef = useRef(onButton); onRef.current = onButton;
  const examineRef = useRef(examinePatient); examineRef.current = examinePatient;
  const interveneRef = useRef(intervenePatient); interveneRef.current = intervenePatient;
  const performAbcdeRef = useRef(performAbcdeAssessment); performAbcdeRef.current = performAbcdeAssessment;
  const administerMedRef = useRef(administerMedication); administerMedRef.current = administerMedication;
  const consultStaffRef = useRef(consultStaff); consultStaffRef.current = consultStaff;
  const handleSpeechRef = useRef(handleSpeech); handleSpeechRef.current = handleSpeech;

  // Desktop Keyboard Accessibility & Navigation Listener (Phase 8 / WCAG 2.1 AA)
  useEffect(() => {
    const onKeyDown = (e) => {
      handleKeyboardNavigation(e, {
        onMoveForward: () => {
          const { camera, controls } = eng.current;
          if (camera && controls) {
            const dir = new THREE.Vector3();
            camera.getWorldDirection(dir);
            dir.y = 0;
            dir.normalize();
            camera.position.addScaledVector(dir, 0.35);
            controls.target.addScaledVector(dir, 0.35);
            controls.update();
          }
        },
        onMoveBackward: () => {
          const { camera, controls } = eng.current;
          if (camera && controls) {
            const dir = new THREE.Vector3();
            camera.getWorldDirection(dir);
            dir.y = 0;
            dir.normalize();
            camera.position.addScaledVector(dir, -0.35);
            controls.target.addScaledVector(dir, -0.35);
            controls.update();
          }
        },
        onStrafeLeft: () => {
          const { camera, controls } = eng.current;
          if (camera && controls) {
            const forward = new THREE.Vector3();
            camera.getWorldDirection(forward);
            forward.y = 0;
            forward.normalize();
            const right = new THREE.Vector3().crossVectors(camera.up, forward).negate();
            right.y = 0;
            right.normalize();
            camera.position.addScaledVector(right, -0.35);
            controls.target.addScaledVector(right, -0.35);
            controls.update();
          }
        },
        onStrafeRight: () => {
          const { camera, controls } = eng.current;
          if (camera && controls) {
            const forward = new THREE.Vector3();
            camera.getWorldDirection(forward);
            forward.y = 0;
            forward.normalize();
            const right = new THREE.Vector3().crossVectors(camera.up, forward).negate();
            right.y = 0;
            right.normalize();
            camera.position.addScaledVector(right, 0.35);
            controls.target.addScaledVector(right, 0.35);
            controls.update();
          }
        },
        onSnapTurnLeft: () => {
          const { camera, controls } = eng.current;
          if (camera && controls) {
            const angle = ((accessibilitySettingsRef.current?.snapTurnAngle || 45) * Math.PI) / 180;
            const offset = new THREE.Vector3().subVectors(camera.position, controls.target);
            offset.applyAxisAngle(new THREE.Vector3(0, 1, 0), angle);
            camera.position.copy(controls.target).add(offset);
            controls.update();
          }
        },
        onSnapTurnRight: () => {
          const { camera, controls } = eng.current;
          if (camera && controls) {
            const angle = ((accessibilitySettingsRef.current?.snapTurnAngle || 45) * Math.PI) / 180;
            const offset = new THREE.Vector3().subVectors(camera.position, controls.target);
            offset.applyAxisAngle(new THREE.Vector3(0, 1, 0), -angle);
            camera.position.copy(controls.target).add(offset);
            controls.update();
          }
        },
        onSetStance: (s) => setCameraStance(s),
        onToggleProfiler: () => {
          if (eng.current.profiler) {
            eng.current.profiler.toggleVisibility();
          }
        },
        onToggleSubtitles: () => {
          setAccessibilitySettings((prev) => {
            const next = { ...prev, subtitlesEnabled: !prev.subtitlesEnabled };
            try { localStorage.setItem('bestie_accessibility_settings', JSON.stringify(next)); } catch { }
            return next;
          });
        },
        onToggleAccessibility: () => {
          setIsAccessibilityOpen((open) => !open);
        },
        onEscape: () => {
          setIsAccessibilityOpen(false);
          setIsDefibOpen(false);
          setIsAbgOpen(false);
          setIsEcgOpen(false);
          setIsSbarOpen(false);
          setIsProcedureOpen(false);
        },
      });
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [setCameraStance]);

  // Redraw in-world HUD panel whenever UI state changes
  useEffect(() => {
    const p = eng.current.panel; if (!p) return;
    const u = ui; const listening = u.voice === 'listening';
    const nav = u.page === 'start' || u.page === 'report' ? [] : NAV.map(([id, label], i) => ({
      id, label, x: 12 + i * 142, y: 104, w: 136, h: 52, active: u.page === id, size: 18,
    }));
    const status = STATE_LABEL[u.voice];
    const statusColor = u.voice === 'error' ? '#ff8a80' : u.voice === 'idle' ? '#a5d6a7' : '#ffd54f';
    const base = { status: u.busy ? 'Working…' : status, statusColor, buttons: [...nav], lines: [] };
    if (u.error) base.lines.push({ text: `⚠ ${u.error}`, color: '#ff8a80', size: 22 });

    let c;
    if (u.page === 'start') {
      c = {
        ...base,
        title: 'Bestie Clinical Sim — Virtual Teaching Hospital',
        lines: [
          ...base.lines,
          { text: 'Fictional training scenario. Emergency Room presentation.', size: 26 },
          { text: 'Workflow: Communicate with patient → Examine → Treat/Stabilize → Order tests → Decide & Hand over.', size: 22, color: '#b0bec5' },
          { text: `Current Patient: ${PATIENT_PHENOTYPES[u.phenotype]?.label || 'Standard'}`, size: 22, color: '#80cbc4' },
          { text: 'Controls: Trigger = point & select · Grip (hold) = push-to-talk mic.', size: 20, color: '#80cbc4' },
          { text: 'Formative educational simulation. Not validated for clinical grading.', size: 20, color: '#ffb74d' },
        ],
        buttons: [{ id: 'start', label: u.busy ? 'Entering Consultation Room…' : 'Enter Consultation Room', x: 232, y: 440, w: 560, h: 100, size: 30, disabled: u.busy }],
        caption: u.caption,
      };
    } else if (u.page === 'talk') {
      c = {
        ...base,
        title: 'History-Taking & Dialogue',
        lines: [
          ...base.lines,
          { text: 'Speak into headset mic (hold Grip or tap Talk below), or select a prompt:', size: 22, color: '#b0bec5' },
        ],
        buttons: [
          ...nav,
          { id: 'talk-btn', label: listening ? '■ Stop & Send Speech' : '● Push to Talk (Hold / Tap)', x: 20, y: 220, w: 984, h: 80, size: 28, active: listening },
          ...QUICK.map(([l], i) => ({ id: 'q:' + i, label: l, x: 20 + (i % 2) * 497, y: 320 + Math.floor(i / 2) * 78, w: 487, h: 68, size: 21 })),
        ],
        caption: u.caption,
      };
    } else if (u.page === 'exam') {
      c = {
        ...base,
        title: 'Bedside Examination & Patient Commands',
        lines: [
          ...base.lines,
          { text: u.lastFinding ? `Last finding: ${u.lastFinding}` : 'Stand by bedside, issue clinical commands, or auscultate landmarks:', size: 20, color: '#80deea' },
        ],
        buttons: [
          ...nav,
          // Row 1: Bedside Stance / Positioning (Y: 175)
          { id: 'stance:bedside-right', label: 'Stand: Bedside (R)', x: 20, y: 175, w: 236, h: 44, size: 16, active: u.currentStance === 'bedside-right' },
          { id: 'stance:bedside-left', label: 'Stand: Bedside (L)', x: 266, y: 175, w: 236, h: 44, size: 16, active: u.currentStance === 'bedside-left' },
          { id: 'stance:face-airway', label: 'Stand: Airway/Face', x: 512, y: 175, w: 236, h: 44, size: 16, active: u.currentStance === 'face-airway' },
          { id: 'stance:back-exam', label: 'Stand: Back Exam', x: 758, y: 175, w: 246, h: 44, size: 16, active: u.currentStance === 'back-exam' },

          // Row 2: Clinical Patient Verbal Commands (Y: 228)
          { id: 'cmd:breathe', label: '🫁 Deep Breath', x: 20, y: 228, w: 188, h: 46, size: 17 },
          { id: 'cmd:ah', label: '👄 Say "Ah"', x: 218, y: 228, w: 188, h: 46, size: 17 },
          { id: 'cmd:turn_head', label: '🔄 Turn Head (JVP)', x: 416, y: 228, w: 188, h: 46, size: 16 },
          { id: 'cmd:sit_forward', label: '🪑 Sit Forward', x: 614, y: 228, w: 188, h: 46, size: 17 },
          { id: 'cmd:squeeze', label: '🤝 Squeeze Hands', x: 812, y: 228, w: 192, h: 46, size: 16 },

          // Row 3 & 4: Core Physical Examination Manoeuvres (Y: 284)
          ...VR_EXAMINATIONS.slice(0, 8).map(([id, label], i) => ({
            id: 'exam:' + id,
            label,
            x: 20 + (i % 2) * 497,
            y: 284 + Math.floor(i / 2) * 54,
            w: 487,
            h: 48,
            size: 16,
            disabled: u.busy,
          })),

          // Row 5: Phenotype / Appearance Selection (Y: 510)
          ...Object.values(PATIENT_PHENOTYPES).map((pheno, i) => ({
            id: 'pheno:' + pheno.id,
            label: (u.phenotype === pheno.id ? '✓ ' : '') + pheno.label,
            x: 20 + (i % 2) * 497,
            y: 510 + Math.floor(i / 2) * 44,
            w: 487,
            h: 38,
            size: 15,
            active: u.phenotype === pheno.id,
          })),
        ],
        caption: u.caption,
      };
    } else if (u.page === 'treat') {
      c = {
        ...base,
        title: 'Immediate Treatment & Stabilization',
        lines: [
          ...base.lines,
          { text: 'Select an emergency clinical intervention (changes patient physiology in real time):', size: 22, color: '#b0bec5' },
        ],
        buttons: [
          ...nav,
          ...VR_INTERVENTIONS.map(([id, label], i) => ({
            id: 'treat:' + id,
            label: (id === 'oxygen' && u.oxygenActive ? '✓ ' : '') + label,
            x: 20,
            y: 205 + i * 68,
            w: 984,
            h: 58,
            size: 22,
            active: id === 'oxygen' ? u.oxygenActive : false,
            disabled: u.busy,
          })),
        ],
        caption: u.caption,
      };
    } else if (u.page === 'ehr') {
      const v = u.vitals || {};
      c = {
        ...base,
        title: 'Bedside EHR & SBAR Handover Workstation',
        lines: [
          ...base.lines,
          { text: '• NEWS2 Score: 11 (High Clinical Risk — Trigger Emergency Outreach)', size: 22, color: '#ff8a80' },
          { text: `• Observations: RR ${v.rr || 32}/min, SpO2 ${v.spo2 || 88}%, HR ${v.hr || 124}/min, BP ${v.sbp || 92}/${v.dbp || 58}`, size: 20 },
          { text: '• Active eMAR Orders: Supplemental O2 mask, IV crystalloid, Blood cultures stat', size: 20, color: '#80cbc4' },
          { text: '• SBAR Handover to Senior Registrar:', size: 20, color: '#ffd54f' },
          { text: `   S (Situation): ${u.sbar.situation || 'Tap Dictate below'}`, size: 18 },
          { text: `   B (Background): ${u.sbar.background || 'Tap Dictate below'}`, size: 18 },
          { text: `   A (Assessment): ${u.sbar.assessment || 'Tap Dictate below'}`, size: 18 },
          { text: `   R (Recommendation): ${u.sbar.recommendation || 'Tap Dictate below'}`, size: 18 },
        ],
        buttons: [
          ...nav,
          ...[
            ['sbar:situation', 'Dictate Situation'],
            ['sbar:background', 'Dictate Background'],
            ['sbar:assessment', 'Dictate Assessment'],
            ['sbar:recommendation', 'Dictate Recommendation'],
          ].map(([k, l], i) => ({
            id: 'dict:' + k,
            label: listening && eng.current.target === k ? '■ Stop' : '● ' + l,
            x: 20 + i * 248,
            y: 560,
            w: 238,
            h: 60,
            size: 16,
            active: listening && eng.current.target === k,
          })),
        ],
        caption: u.caption,
      };
    } else if (u.page === 'tests') {
      c = {
        ...base,
        title: 'Diagnostic Investigations',
        lines: [
          ...base.lines,
          { text: 'Select a clinical indication before requesting an investigation:', size: 22, color: '#b0bec5' },
        ],
        buttons: [
          ...nav,
          { id: 'ind', label: `Indication: ${INDICATIONS[u.indication]} (tap to switch)`, x: 20, y: 190, w: 984, h: 58, size: 22 },
          ...VR_TESTS.map(([id, l], i) => ({
            id: 't:' + id,
            label: l,
            x: 20 + (i % 2) * 497,
            y: 270 + Math.floor(i / 2) * 64,
            w: 487,
            h: 56,
            size: 20,
            disabled: u.busy,
          })),
        ],
        caption: u.caption,
      };
      if (u.lastResult) {
        c.lines.push({ text: `${u.lastResult.name}: ${u.lastResult.result}`, size: 22, color: '#80deea' });
        c.lines.push({ text: u.lastResult.interpretation, size: 20, color: '#b0bec5' });
      }
    } else if (u.page === 'decide') {
      c = {
        ...base,
        title: 'Clinical Reasoning & Management Plan',
        lines: [
          ...base.lines,
          { text: `Differential: ${u.differential.join(', ') || 'None recorded'}`, size: 20 },
          { text: `Final Diagnosis: ${u.diagnosis || 'None recorded'}`, size: 20 },
          { text: `Interpretation: ${u.reasoning || 'None recorded'}`, size: 20 },
        ],
        buttons: [
          ...nav,
          ...[
            ['differential', 'Dictate Differential'],
            ['diagnosis', 'Dictate Diagnosis'],
            ['reasoning', 'Dictate Interpretation'],
          ].map(([k, l], i) => ({
            id: 'dict:' + k,
            label: listening && eng.current.target === k ? '■ Stop' : '● ' + l,
            x: 20 + i * 332,
            y: 250,
            w: 322,
            h: 56,
            size: 20,
            active: listening && eng.current.target === k,
          })),
          ...VR_MANAGEMENT.map((m, i) => ({
            id: 'm:' + i,
            label: (u.management.includes(m) ? '✓ ' : '') + m,
            x: 20 + (i % 2) * 497,
            y: 330 + Math.floor(i / 2) * 56,
            w: 487,
            h: 50,
            size: 18,
            active: u.management.includes(m),
          })),
          { id: 'finish', label: u.busy ? 'Submitting…' : 'Submit & Receive Debrief →', x: 20, y: 650, w: 984, h: 84, size: 28, disabled: u.busy },
        ],
        caption: u.caption,
      };
    } else if (u.page === 'report') {
      const r = u.report || {};
      const simEv = r.simulation_evidence || {};
      c = {
        ...base,
        title: 'Formative Clinical Debrief & Performance',
        lines: [
          ...base.lines,
          { text: `Formative Score: ${r.score}/100 · Clinical Competency Debrief`, color: '#ffd54f', size: 26 },
          { text: `Case Diagnosis: ${r.hidden_case_diagnosis || '—'}`, size: 22 },
          { text: `Patient Status at End: ${simEv.final_status ? simEv.final_status.toUpperCase() : 'Reviewed'}`, size: 20, color: '#80cbc4' },
          ...(r.critical_flags || []).map((f) => ({ text: `⚑ Safety Check: ${f}`, color: '#ff8a80', size: 20 })),
          ...(r.domains || []).slice(0, 4).map((d) => ({
            text: `${d.status === 'evidence observed' ? '✓' : '!'} ${d.domain}: ${d.feedback}`,
            size: 19,
            color: d.status === 'evidence observed' ? '#a5d6a7' : '#ffcc80',
          })),
          { text: 'Review findings and actions with your clinical supervisor.', size: 18, color: '#b0bec5' },
        ],
        buttons: [{ id: 'restart', label: 'Restart Simulation / New Case', x: 262, y: 670, w: 500, h: 72, size: 26 }],
        caption: u.caption,
      };
    }

    c.lineY = u.page === 'tests' ? 520 : u.page === 'decide' ? 170 : 170;
    p.draw(c);
  }, [ui]);

  // Request immersive WebXR session reliably (with optional hand-tracking & reference-space fallback)
  const enterVR = async () => {
    try {
      await startWebXRSession(navigator, eng.current.renderer);
      if (uiRef.current.page === 'start') {
        startEncounter();
      }
    } catch (e) {
      patch({ error: 'Could not start VR session: ' + (e?.message || 'Unsupported device') });
    }
  };

  if (vrAuthChecking) {
    return (
      <div style={{ minHeight: '100vh', display: 'grid', placeItems: 'center', background: '#07111a', color: '#e2e8f0', fontFamily: 'system-ui, sans-serif' }}>
        <div style={{ textAlign: 'center' }}>
          <div style={{ fontSize: '28px', marginBottom: '10px' }}>🥽</div>
          <b style={{ display: 'block', marginBottom: '4px' }}>BESTIE CLINICAL SIM · 3D CLINICAL BAY</b>
          <small style={{ color: '#94a3b8' }}>Verifying institutional authorization…</small>
        </div>
      </div>
    );
  }

  if (!vrAccount) {
    return (
      <AnimatedAuthModal
        isOpen={true}
        canClose={false}
        onAuthenticated={(u) => setVrAccount(u)}
      />
    );
  }

  if (!canLaunchVr(vrAccount)) {
    const roleLabel = getRoleMeta(vrAccount.role).label;
    return (
      <div style={{ minHeight: '100vh', display: 'grid', placeItems: 'center', background: '#090d16', color: '#f8fafc', fontFamily: 'system-ui, sans-serif', padding: 24 }}>
        <div style={{ maxWidth: 480, background: '#0f172a', border: '1px solid #334155', borderRadius: 16, padding: 28, textAlign: 'center', boxShadow: '0 24px 60px rgba(0,0,0,0.45)' }}>
          <div style={{ fontSize: 36, marginBottom: 10 }}>🔒</div>
          <h2 style={{ margin: '0 0 8px' }}>Role Access Restricted</h2>
          <p style={{ margin: '0 0 18px', color: '#94a3b8', lineHeight: 1.5, fontSize: 14 }}>
            Your active institutional role (<b>{roleLabel}</b>) is scoped to your specialist/administrative web portal rather than the 3D bedside clinical ward.
          </p>
          <a
            href="/"
            style={{ display: 'inline-block', padding: '10px 20px', background: '#0284c7', color: '#ffffff', textDecoration: 'none', borderRadius: 8, fontWeight: 700, fontSize: 14 }}
          >
            ← Return to Your Role Portal
          </a>
        </div>
      </div>
    );
  }

  const vrRoleMeta = getRoleMeta(vrAccount.role);
  const isEducatorObserver = EDUCATOR_ROLES.has(vrAccount.role);
  const canOrderDiagnosticsVr = hasPermission(vrAccount, 'investigation:order') && !isEducatorObserver;
  const canPrescribeVr = (hasPermission(vrAccount, 'prescription:draft') || hasPermission(vrAccount, 'prescription:create') || hasPermission(vrAccount, 'prescription:approve')) && !isEducatorObserver;
  const canAdministerVr = (hasPermission(vrAccount, 'medication:administer') || ['medical_student', 'nursing_student', 'learner'].includes(vrAccount.role)) && !isEducatorObserver;

  return (
    <div style={{ font: '15px system-ui', color: '#eceff1', background: '#0a1017', minHeight: '100vh', display: 'flex', flexDirection: 'column' }}>
      {/* Meta Quest Headset Entry Banner (shown only when WebXR VR session is detected) */}
      {xr.vr && !ui.inVR && (
        <div style={{
          background: 'linear-gradient(90deg, #1e3a8a, #0369a1)',
          color: '#ffffff',
          padding: '10px 18px',
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          flexWrap: 'wrap',
          gap: 12,
          borderBottom: '2px solid #38bdf8',
        }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
            <span style={{ fontSize: '24px' }}>🥽</span>
            <div>
              <div style={{ fontWeight: 800, fontSize: '14px', letterSpacing: '0.04em' }}>META QUEST WEBXR READY</div>
              <div style={{ fontSize: '12px', color: '#bae6fd' }}>Click to step inside the stereoscopic 3D Emergency Room.</div>
            </div>
          </div>
          <button
            onClick={enterVR}
            style={{
              background: '#22c55e',
              color: '#ffffff',
              border: 'none',
              borderRadius: 6,
              padding: '8px 18px',
              fontSize: '14px',
              fontWeight: 800,
              cursor: 'pointer',
            }}
          >
            ➔ Enter Immersive VR
          </button>
        </div>
      )}

      <header style={{ padding: '8px 16px', background: '#090d16', borderBottom: '1px solid #1e293b', display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 10 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <span style={{ fontSize: '18px' }}>🏥</span>
            <span style={{ fontWeight: 800, fontSize: '14px', letterSpacing: '0.05em', color: '#f8fafc' }}>
              BESTIE CLINICAL SIM <span style={{ color: '#38bdf8', fontWeight: 600 }}>· 3D CLINICAL BAY</span>
            </span>
          </div>
          <span style={{ padding: '3px 9px', borderRadius: 999, fontSize: 11, fontWeight: 700, background: vrRoleMeta.badgeBg, color: vrRoleMeta.badgeColor }}>
            {vrRoleMeta.label} · {vrAccount.display_name}
          </span>
          {isEducatorObserver && (
            <span style={{ padding: '3px 8px', borderRadius: 4, fontSize: 11, fontWeight: 700, background: '#5b21b6', color: '#ede9fe' }}>
              👁️ FACULTY OBSERVER MODE
            </span>
          )}
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: '12px' }}>
          <span style={{ background: DEPARTMENTS[ui.department]?.badgeColor || '#dc2626', color: '#fff', padding: '3px 8px', borderRadius: 4, fontWeight: 700, letterSpacing: '0.03em' }}>
            {DEPARTMENTS[ui.department]?.badge || 'RESUS · HIGH ACUITY'}
          </span>
          <button
            onClick={() => {
              const next = !ui.telemetrySound;
              patch({ telemetrySound: next });
              if (next) {
                const hr = parseInt(ui.vitals?.hr || '124', 10);
                const spo2 = parseInt(ui.vitals?.spo2 || '88', 10);
                eng.current.stethAudio?.startTelemetryTone(hr, spo2);
              } else {
                eng.current.stethAudio?.stopTelemetryTone();
              }
            }}
            style={{
              background: ui.telemetrySound ? 'rgba(34, 197, 94, 0.2)' : '#1e293b',
              color: ui.telemetrySound ? '#4ade80' : '#94a3b8',
              border: ui.telemetrySound ? '1px solid #22c55e' : '1px solid #475569',
              padding: '3px 8px',
              borderRadius: 4,
              cursor: 'pointer',
              fontSize: '12px',
              fontWeight: 600,
            }}
            title="Toggle bedside monitor ECG pulse tone"
          >
            {ui.telemetrySound ? '🔊 Pulse Tone: ON' : '🔈 Pulse Tone: MUTE'}
          </button>
          <button
            type="button"
            onClick={() => setIsAccessibilityOpen(true)}
            data-testid="accessibility-btn"
            style={{
              background: '#1e293b',
              color: '#38bdf8',
              border: '1px solid #38bdf8',
              padding: '3px 8px',
              borderRadius: 4,
              cursor: 'pointer',
              fontSize: '12px',
              fontWeight: 600,
            }}
            title="Open Accessibility & Comfort Settings (Key: A)"
          >
            ♿ Accessibility (A)
          </button>
          <button
            type="button"
            onClick={() => {
              if (eng.current.profiler) {
                eng.current.profiler.toggleVisibility();
              }
            }}
            data-testid="profiler-btn"
            style={{
              background: '#1e293b',
              color: '#a78bfa',
              border: '1px solid #a78bfa',
              padding: '3px 8px',
              borderRadius: 4,
              cursor: 'pointer',
              fontSize: '12px',
              fontWeight: 600,
            }}
            title="Toggle Quest Performance Profiler HUD (Key: P)"
          >
            ⚡ Profiler (P)
          </button>
          <span
            data-testid="vr-avatar-mode"
            style={{
              background: avatarMode === 'glb' ? 'rgba(16, 185, 129, 0.18)' : 'rgba(148, 163, 184, 0.15)',
              color: avatarMode === 'glb' ? '#6ee7b7' : '#cbd5e1',
              padding: '3px 8px',
              borderRadius: 4,
              border: avatarMode === 'glb' ? '1px solid rgba(16, 185, 129, 0.45)' : '1px solid rgba(148, 163, 184, 0.3)',
              fontWeight: 600,
            }}
            title="Truthful 3D digital human render mode (Procedural Anatomical Rig vs Rigged GLB Human)"
          >
            {avatarMode === 'glb' ? `🧬 ${avatarLabel}` : `🧍 ${avatarLabel}`}
          </span>
          <input
            ref={glbFileInputRef}
            type="file"
            accept=".glb,.gltf"
            style={{ display: 'none' }}
            onChange={handleLoadPatientGlbFile}
          />
          <button
            type="button"
            onClick={() => glbFileInputRef.current?.click()}
            data-testid="load-human-glb-btn"
            style={{
              background: '#0f293d',
              color: '#7dd3fc',
              border: '1px solid #0284c7',
              padding: '3px 8px',
              borderRadius: 4,
              cursor: 'pointer',
              fontSize: '12px',
              fontWeight: 600,
            }}
            title="Optional: load an external rigged .glb file locally (no photorealistic .glb models are bundled in this build)"
          >
            🧍 Load External .glb
          </button>
          {avatarMode === 'glb' && (
            <button
              type="button"
              onClick={handleResetPatientRig}
              style={{
                background: '#1e293b',
                color: '#fca5a5',
                border: '1px solid #ef4444',
                padding: '3px 8px',
                borderRadius: 4,
                cursor: 'pointer',
                fontSize: '12px',
                fontWeight: 600,
              }}
              title="Unload custom GLB and restore built-in procedural anatomical rig"
            >
              ↺ Reset Rig
            </button>
          )}
          <span
            title={xr.userMessage || 'WebXR device capability status'}
            style={{ background: 'rgba(56, 189, 248, 0.15)', color: '#38bdf8', padding: '3px 8px', borderRadius: 4, border: '1px solid rgba(56, 189, 248, 0.3)' }}
          >
            {xr.checked ? (xr.vr ? 'WebXR Ready' : (webglUnavailable ? 'WebGL Unavailable (Use Web Chart)' : 'Desktop 3D Fallback')) : 'Checking XR…'}
          </span>
          <a
            href="/"
            style={{ background: '#1e293b', color: '#e2e8f0', textDecoration: 'none', padding: '4px 10px', borderRadius: 4, border: '1px solid #334155', fontWeight: 600 }}
          >
            ← Web Chart
          </a>
        </div>
      </header>

      <div style={{ position: 'relative', flex: 1, minHeight: 400, display: 'flex' }}>
        <div ref={mountRef} data-testid="vr-canvas" style={{ flex: 1, minHeight: 400 }} />
        {/* Floating Quick Camera View Presets (Bedside, Face Close-up, Foot Overview, Back Exam) */}
        <div
          aria-label="3D Camera View Presets"
          style={{
            position: 'absolute',
            top: 10,
            left: 12,
            display: 'flex',
            gap: 6,
            flexWrap: 'wrap',
            zIndex: 5,
            pointerEvents: 'auto',
          }}
        >
          {[
            ['bedside-right', '🩺 Bedside'],
            ['face-airway', '👁️ Face Close-up'],
            ['foot-of-bed', '🏥 Room View'],
            ['back-exam', '🫁 Back Exam'],
          ].map(([stanceKey, label]) => {
            const active = ui.currentStance === stanceKey;
            return (
              <button
                key={stanceKey}
                type="button"
                onClick={() => setCameraStance(stanceKey)}
                data-testid={`vr-cam-${stanceKey}`}
                style={{
                  background: active ? 'rgba(2, 132, 199, 0.92)' : 'rgba(15, 23, 42, 0.78)',
                  color: active ? '#ffffff' : '#e2e8f0',
                  border: active ? '1px solid #38bdf8' : '1px solid rgba(148, 163, 184, 0.35)',
                  backdropFilter: 'blur(6px)',
                  padding: '4px 10px',
                  borderRadius: 999,
                  fontSize: '12px',
                  fontWeight: 600,
                  cursor: 'pointer',
                }}
              >
                {label}
              </button>
            );
          })}
        </div>
      </div>

      <section style={{ padding: '10px 14px', background: '#0f172a', display: 'grid', gap: 6, borderTop: '1px solid #1e293b' }} aria-live="polite">
        {/* Status Line */}
        <div style={{ display: 'flex', justifyContent: 'space-between', flexWrap: 'wrap', gap: 6, fontSize: '14px' }}>
          <div>
            <b>Sim Status:</b> <span data-testid="vr-status" style={{ color: '#67e8f9' }}>{STATE_LABEL[ui.voice]}</span> · <b>Time:</b> T+{Math.floor(ui.clockMin)}m · <b>Patient:</b> <span style={{ color: ui.statusLabel.toLowerCase().includes('improv') ? '#4ade80' : '#f87171', fontWeight: 700 }}>{ui.statusLabel.toUpperCase()}</span>
          </div>
          {accessibilitySettings.subtitlesEnabled && (
            <div
              style={{
                color: '#cbd5e1',
                ...resolveSubtitleStyle(accessibilitySettings),
              }}
              data-testid="vr-caption"
            >
              {ui.caption}
            </div>
          )}
        </div>

        {/* Sensory, Touch & Vital Assessment Telemetry Bar */}
        <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', background: '#1e293b', padding: '6px 10px', borderRadius: 6, fontSize: '13px', border: '1px solid #334155' }}>
          <span>🌡️ <b>Tactile Temp:</b> 39.1 °C (Pyrexia / Hot to touch)</span>
          <span>💧 <b>Skin Moisture:</b> Diaphoretic (Cold Sweats)</span>
          <span>🫀 <b>Radial Pulse:</b> {ui.vitals?.hr || 124} bpm (Bounding, Regular)</span>
          <span>🫁 <b>Work of Breathing:</b> {ui.vitals?.rr || 32}/min (Accessory Muscles Active)</span>
          <span>🖐️ <b>Capillary Refill:</b> &lt; 2.0s (Normal Perfusion)</span>
        </div>

        {ui.error && (
          <div role="alert" style={{ color: '#ff8a80', fontSize: '14px' }}>
            {ui.error} <button onClick={() => eng.current.retry?.()}>Retry</button>
          </div>
        )}

        {pendingDictation && (
          <div
            role="region"
            aria-label="VR dictated transcript approval required"
            data-testid="vr-transcript-approval"
            style={{
              background: '#1e293b',
              border: '1px solid #14b8a6',
              borderRadius: 8,
              padding: '10px 12px',
              display: 'grid',
              gap: 8,
            }}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 6 }}>
              <span style={{ fontSize: 12, fontWeight: 700, color: '#5eead4', letterSpacing: '0.04em' }}>
                REVIEW DICTATED TRANSCRIPT BEFORE SUBMITTING ({pendingDictation.target.toUpperCase()})
              </span>
              <span style={{ fontSize: 11, color: '#94a3b8' }}>Not submitted until you click Approve</span>
            </div>
            {pendingDictation.uncertainTerms?.length > 0 && (
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, fontSize: 12 }}>
                {pendingDictation.uncertainTerms.map((u, idx) => (
                  <span key={idx} style={{ background: 'rgba(245, 158, 11, 0.2)', border: '1px solid #f59e0b', color: '#fde68a', padding: '2px 7px', borderRadius: 999 }}>
                    ⚠️ {u.term} ({u.category})
                  </span>
                ))}
              </div>
            )}
            <textarea
              aria-label="Edit VR transcript before approval"
              rows={2}
              value={pendingDictation.editedTranscript}
              onChange={(e) => setPendingDictation((prev) => (prev ? { ...prev, editedTranscript: e.target.value } : prev))}
              style={{
                width: '100%',
                background: '#0f172a',
                color: '#f8fafc',
                border: '1px solid #334155',
                borderRadius: 6,
                padding: '6px 8px',
                fontSize: 13,
              }}
            />
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              <button
                type="button"
                onClick={async () => {
                  const approved = pendingDictation.editedTranscript.trim();
                  const target = pendingDictation.target;
                  setPendingDictation(null);
                  if (approved) await handleSpeechRef.current(target, approved);
                }}
                disabled={!pendingDictation.editedTranscript.trim()}
                style={{ background: '#0d9488', color: '#fff', border: 'none', borderRadius: 6, padding: '6px 12px', fontWeight: 700, cursor: 'pointer' }}
              >
                ✓ Approve & Submit
              </button>
              <button
                type="button"
                onClick={() => {
                  const target = pendingDictation.target;
                  setPendingDictation(null);
                  voiceToggle(target);
                }}
                style={{ background: '#334155', color: '#f8fafc', border: '1px solid #475569', borderRadius: 6, padding: '6px 12px', cursor: 'pointer' }}
              >
                ↻ Retry
              </button>
              <button
                type="button"
                onClick={() => setPendingDictation(null)}
                style={{ background: 'transparent', color: '#cbd5e1', border: '1px solid #475569', borderRadius: 6, padding: '6px 12px', cursor: 'pointer' }}
              >
                ✕ Discard
              </button>
            </div>
          </div>
        )}

        {isEducatorObserver && (
          <div style={{ background: 'rgba(91, 33, 182, 0.25)', border: '1px solid #7c3aed', borderRadius: 6, padding: '6px 10px', fontSize: 12, color: '#ddd6fe' }}>
            <b>👁️ Faculty Observer Mode:</b> You have live telemetry inspection, camera positioning, and diagnostic review access. Bedside prescribing & medication delivery remain restricted to clinical/learner roles.
          </div>
        )}

        {/* Compact 4-Tab Docked Clinical Workstation */}
        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center', borderBottom: '1px solid #334155', paddingBottom: 6 }}>
          {[
            ['examine', '🩺 Examine & ABCDE'],
            ...(!isEducatorObserver ? [['procedures', '💉 Procedures & Meds']] : []),
            ['orders', '🔬 Diagnostics & Team'],
            ['room', '🏥 Ward & Scenario'],
          ].map(([tKey, tLabel]) => (
            <button
              key={tKey}
              type="button"
              onClick={() => setHudTab(tKey)}
              style={{
                padding: '5px 12px',
                borderRadius: 6,
                border: hudTab === tKey ? '1px solid #38bdf8' : '1px solid #334155',
                background: hudTab === tKey ? '#0284c7' : '#1e293b',
                color: '#ffffff',
                fontSize: 12,
                fontWeight: 700,
                cursor: 'pointer',
              }}
            >
              {tLabel}
            </button>
          ))}
        </div>

        {/* TAB 1: EXAMINE & ABCDE */}
        {hudTab === 'examine' && (
          <div style={{ display: 'grid', gap: 6 }}>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center' }}>
              <span style={{ fontSize: 12, color: '#38bdf8', fontWeight: 700 }}>ABCDE Survey:</span>
              <button onClick={() => performAbcdeAssessment('airway')} style={{ padding: '4px 9px', background: '#2563eb', color: '#fff', border: 'none', borderRadius: 4, cursor: 'pointer', fontSize: 12, fontWeight: 700 }}>[A] Airway</button>
              <button onClick={() => performAbcdeAssessment('breathing')} style={{ padding: '4px 9px', background: '#059669', color: '#fff', border: 'none', borderRadius: 4, cursor: 'pointer', fontSize: 12, fontWeight: 700 }}>[B] Breathing</button>
              <button onClick={() => performAbcdeAssessment('circulation')} style={{ padding: '4px 9px', background: '#dc2626', color: '#fff', border: 'none', borderRadius: 4, cursor: 'pointer', fontSize: 12, fontWeight: 700 }}>[C] Circulation</button>
              <button onClick={() => performAbcdeAssessment('disability')} style={{ padding: '4px 9px', background: '#7c3aed', color: '#fff', border: 'none', borderRadius: 4, cursor: 'pointer', fontSize: 12, fontWeight: 700 }}>[D] Disability</button>
              <button onClick={() => performAbcdeAssessment('exposure')} style={{ padding: '4px 9px', background: '#d97706', color: '#fff', border: 'none', borderRadius: 4, cursor: 'pointer', fontSize: 12, fontWeight: 700 }}>[E] Exposure</button>
            </div>
            <div style={{ display: 'flex', gap: 5, flexWrap: 'wrap', alignItems: 'center' }}>
              <span style={{ fontSize: 12, color: '#4ade80', fontWeight: 700 }}>Exam & Auscultation:</span>
              <button onClick={() => examinePatient('palpate:radial')} style={{ padding: '3px 8px', background: '#dc2626', color: '#fff', border: 'none', borderRadius: 4, cursor: 'pointer', fontSize: 12 }}>💓 Radial Pulse</button>
              <button onClick={() => examinePatient('palpate:temperature')} style={{ padding: '3px 8px', background: '#b91c1c', color: '#fff', border: 'none', borderRadius: 4, cursor: 'pointer', fontSize: 12 }}>🌡️ Temp</button>
              <button onClick={() => examinePatient('palpate:pupils')} style={{ padding: '3px 8px', background: '#eab308', color: '#0f172a', border: 'none', borderRadius: 4, cursor: 'pointer', fontSize: 12, fontWeight: 600 }}>🔦 Pupils</button>
              <button onClick={() => examinePatient('test:crt')} style={{ padding: '3px 8px', background: '#0284c7', color: '#fff', border: 'none', borderRadius: 4, cursor: 'pointer', fontSize: 12 }}>🖐️ CRT</button>
              <button onClick={() => examinePatient('palpate:edema')} style={{ padding: '3px 8px', background: '#64748b', color: '#fff', border: 'none', borderRadius: 4, cursor: 'pointer', fontSize: 12 }}>🦵 Edema</button>
              <button onClick={() => examinePatient('palpate:trachea')} style={{ padding: '3px 8px', background: '#475569', color: '#fff', border: 'none', borderRadius: 4, cursor: 'pointer', fontSize: 12 }}>📍 Trachea</button>
              <button onClick={() => examinePatient('auscultate:aortic')} style={{ padding: '3px 8px', background: '#059669', color: '#fff', border: 'none', borderRadius: 4, cursor: 'pointer', fontSize: 12 }}>❤️ Aortic</button>
              <button onClick={() => examinePatient('auscultate:mitral')} style={{ padding: '3px 8px', background: '#059669', color: '#fff', border: 'none', borderRadius: 4, cursor: 'pointer', fontSize: 12 }}>❤️ Mitral</button>
              <button onClick={() => examinePatient('auscultate:right_lower')} style={{ padding: '3px 8px', background: '#0d9488', color: '#fff', border: 'none', borderRadius: 4, cursor: 'pointer', fontSize: 12 }}>🫁 RLL Base</button>
              <button onClick={() => examinePatient('auscultate:left_lower')} style={{ padding: '3px 8px', background: '#0d9488', color: '#fff', border: 'none', borderRadius: 4, cursor: 'pointer', fontSize: 12 }}>🫁 LLL Base</button>
            </div>
            <div style={{ display: 'flex', gap: 5, flexWrap: 'wrap', alignItems: 'center' }}>
              <span style={{ fontSize: 12, color: '#94a3b8', fontWeight: 700 }}>Patient Commands:</span>
              <button onClick={() => commandPatient('breathe')} disabled={ui.busy || ui.page === 'start'} style={{ padding: '3px 8px', background: '#0284c7', color: '#fff', border: 'none', borderRadius: 4, cursor: 'pointer', fontSize: 12 }}>🫁 Deep Breath</button>
              <button onClick={() => commandPatient('ah')} disabled={ui.busy || ui.page === 'start'} style={{ padding: '3px 8px', background: '#0284c7', color: '#fff', border: 'none', borderRadius: 4, cursor: 'pointer', fontSize: 12 }}>👄 Say "Ah"</button>
              <button onClick={() => commandPatient('turn_head')} disabled={ui.busy || ui.page === 'start'} style={{ padding: '3px 8px', background: '#0284c7', color: '#fff', border: 'none', borderRadius: 4, cursor: 'pointer', fontSize: 12 }}>🔄 Turn Head (JVP)</button>
              <button onClick={() => commandPatient('sit_forward')} disabled={ui.busy || ui.page === 'start'} style={{ padding: '3px 8px', background: '#0284c7', color: '#fff', border: 'none', borderRadius: 4, cursor: 'pointer', fontSize: 12 }}>🪑 Sit Forward</button>
              <button onClick={() => commandPatient('lie_back')} disabled={ui.busy || ui.page === 'start'} style={{ padding: '3px 8px', background: '#475569', color: '#fff', border: 'none', borderRadius: 4, cursor: 'pointer', fontSize: 12 }}>🛏️ Lie Back</button>
              <button onClick={() => commandPatient('squeeze')} disabled={ui.busy || ui.page === 'start'} style={{ padding: '3px 8px', background: '#0284c7', color: '#fff', border: 'none', borderRadius: 4, cursor: 'pointer', fontSize: 12 }}>🤝 Grip Strength</button>
              <button onClick={() => commandPatient('crt')} disabled={ui.busy || ui.page === 'start'} style={{ padding: '3px 8px', background: '#0284c7', color: '#fff', border: 'none', borderRadius: 4, cursor: 'pointer', fontSize: 12 }}>🖐️ Fingernail CRT</button>
            </div>
          </div>
        )}

        {/* TAB 2: PROCEDURES & MEDICATIONS */}
        {hudTab === 'procedures' && !isEducatorObserver && (
          <div style={{ display: 'grid', gap: 6 }}>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center' }}>
              <span style={{ fontSize: 12, color: '#f43f5e', fontWeight: 700 }}>Bedside Interventions:</span>
              <button onClick={() => { setActiveProcedureKey('iv_cannulation'); setIsProcedureOpen(true); }} style={{ padding: '4px 10px', background: '#0284c7', color: '#fff', border: 'none', borderRadius: 4, cursor: 'pointer', fontSize: 12, fontWeight: 700 }}>💉 Bedside Procedures (IV / BVM / ECG)</button>
              <button onClick={() => setIsDefibOpen(true)} style={{ padding: '4px 10px', background: '#dc2626', color: '#fff', border: 'none', borderRadius: 4, cursor: 'pointer', fontSize: 12, fontWeight: 700 }}>⚡ Biphasic Defibrillator & ALS</button>
              <button onClick={() => setIsSbarOpen(true)} style={{ padding: '4px 10px', background: '#059669', color: '#fff', border: 'none', borderRadius: 4, cursor: 'pointer', fontSize: 12, fontWeight: 700 }}>📋 SBAR Handover (EHR)</button>
            </div>
            {(canPrescribeVr || canAdministerVr) && (
              <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center' }}>
                <span style={{ fontSize: 12, color: '#a7f3d0', fontWeight: 700 }}>{canPrescribeVr ? 'Medication & eMAR Tray:' : 'Nursing eMAR / Fluids:'}</span>
                {canPrescribeVr && (
                  <>
                    <button onClick={() => administerMedication('ceftriaxone')} style={{ padding: '4px 8px', background: '#0369a1', color: '#fff', border: 'none', borderRadius: 4, cursor: 'pointer', fontSize: 12, fontWeight: 600 }}>💉 IV Ceftriaxone 2g</button>
                    <button onClick={() => administerMedication('artesunate')} style={{ padding: '4px 8px', background: '#b91c1c', color: '#fff', border: 'none', borderRadius: 4, cursor: 'pointer', fontSize: 12, fontWeight: 600 }}>💉 Antimalarial Protocol</button>
                    <button onClick={() => administerMedication('morphine')} style={{ padding: '4px 8px', background: '#d97706', color: '#fff', border: 'none', borderRadius: 4, cursor: 'pointer', fontSize: 12, fontWeight: 600 }}>💉 IV Morphine 5mg</button>
                    <button onClick={() => administerMedication('epinephrine')} style={{ padding: '4px 8px', background: '#be123c', color: '#fff', border: 'none', borderRadius: 4, cursor: 'pointer', fontSize: 12, fontWeight: 600 }}>⚡ IV Resus Fluid / Epi</button>
                  </>
                )}
                {canAdministerVr && (
                  <>
                    <button onClick={() => administerMedication('salbutamol')} style={{ padding: '4px 8px', background: '#0284c7', color: '#fff', border: 'none', borderRadius: 4, cursor: 'pointer', fontSize: 12, fontWeight: 600 }}>💨 High-Flow O₂ / Neb</button>
                    <button onClick={() => administerMedication('fluids')} style={{ padding: '4px 8px', background: '#0d9488', color: '#fff', border: 'none', borderRadius: 4, cursor: 'pointer', fontSize: 12, fontWeight: 600 }}>💧 0.9% Saline 500mL</button>
                  </>
                )}
              </div>
            )}
          </div>
        )}

        {/* TAB 3: DIAGNOSTICS & TEAM */}
        {hudTab === 'orders' && (
          <div style={{ display: 'grid', gap: 6 }}>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center' }}>
              <span style={{ fontSize: 12, color: '#f59e0b', fontWeight: 700 }}>Diagnostics:</span>
              <button onClick={() => setIsAbgOpen(true)} style={{ padding: '4px 9px', background: '#0284c7', color: '#fff', border: 'none', borderRadius: 4, cursor: 'pointer', fontSize: 12, fontWeight: 700 }}>🩸 Arterial Blood Gas (ABG)</button>
              <button onClick={() => setIsEcgOpen(true)} style={{ padding: '4px 9px', background: '#991b1b', color: '#fff', border: 'none', borderRadius: 4, cursor: 'pointer', fontSize: 12, fontWeight: 700 }}>📈 12-Lead ECG</button>
              {(canOrderDiagnosticsVr || isEducatorObserver) && (
                <>
                  <button onClick={() => examinePatient('tool:pacs')} style={{ padding: '3px 8px', background: '#059669', color: '#fff', border: 'none', borderRadius: 4, cursor: 'pointer', fontSize: 12 }}>🩻 PACS X-Ray & CT</button>
                  <button onClick={() => examinePatient('tool:ultrasound')} style={{ padding: '3px 8px', background: '#0284c7', color: '#fff', border: 'none', borderRadius: 4, cursor: 'pointer', fontSize: 12 }}>📡 eFAST Ultrasound</button>
                  <button onClick={() => examinePatient('tool:ctg')} style={{ padding: '3px 8px', background: '#db2777', color: '#fff', border: 'none', borderRadius: 4, cursor: 'pointer', fontSize: 12 }}>🤰 CTG Fetal Monitor</button>
                </>
              )}
              <button onClick={() => examinePatient('tool:wall_diagnostic')} style={{ padding: '3px 8px', background: '#475569', color: '#fff', border: 'none', borderRadius: 4, cursor: 'pointer', fontSize: 12 }}>👁️ Wall Diagnostic Set</button>
              {!isEducatorObserver && (
                <>
                  <button onClick={() => examinePatient('tool:mayo_stand')} style={{ padding: '3px 8px', background: '#dc2626', color: '#fff', border: 'none', borderRadius: 4, cursor: 'pointer', fontSize: 12 }}>💉 Mayo Thoracostomy</button>
                  <button onClick={() => examinePatient('tool:infant_warmer')} style={{ padding: '3px 8px', background: '#0891b2', color: '#fff', border: 'none', borderRadius: 4, cursor: 'pointer', fontSize: 12 }}>👶 Neonatal Warmer</button>
                </>
              )}
            </div>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center' }}>
              <span style={{ fontSize: 12, color: '#c084fc', fontWeight: 700 }}>Clinical Team Consult:</span>
              <button onClick={() => consultStaff('nurse')} style={{ padding: '4px 9px', background: '#0284c7', color: '#fff', border: 'none', borderRadius: 4, cursor: 'pointer', fontSize: 12, fontWeight: 700 }}>👩‍⚕️ Nurse Amina</button>
              <button onClick={() => consultStaff('student')} style={{ padding: '4px 9px', background: '#059669', color: '#fff', border: 'none', borderRadius: 4, cursor: 'pointer', fontSize: 12, fontWeight: 700 }}>👨‍⚕️ Dr. David (Resident)</button>
              <button onClick={() => consultStaff('consultant')} style={{ padding: '4px 9px', background: '#7e22ce', color: '#fff', border: 'none', borderRadius: 4, cursor: 'pointer', fontSize: 12, fontWeight: 700 }}>👩‍⚕️ Dr. Vance (Consultant)</button>
            </div>
          </div>
        )}

        {/* TAB 4: WARD, STANCES & SCENARIO */}
        {hudTab === 'room' && (
          <div style={{ display: 'grid', gap: 6 }}>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center' }}>
              <span style={{ fontSize: 12, color: '#94a3b8', fontWeight: 700 }}>Camera Stance:</span>
              {[
                ['bedside-right', 'Bedside (Right)'],
                ['bedside-left', 'Bedside (Left)'],
                ['face-airway', 'Airway & Face'],
                ['foot-of-bed', 'Foot of Bed'],
                ['back-exam', 'Back Auscultation'],
              ].map(([sKey, sLabel]) => (
                <button
                  key={sKey}
                  onClick={() => setCameraStance(sKey)}
                  style={{ padding: '4px 9px', background: ui.currentStance === sKey ? '#0891b2' : '#334155', color: '#fff', border: 'none', borderRadius: 4, cursor: 'pointer', fontSize: 12 }}
                >
                  {sLabel}
                </button>
              ))}
            </div>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center' }}>
              <span style={{ fontSize: 12, color: '#38bdf8', fontWeight: 700 }}>Department:</span>
              {Object.values(DEPARTMENTS).map((d) => (
                <button
                  key={d.id}
                  onClick={() => switchDepartment(d.id)}
                  style={{ padding: '3px 9px', borderRadius: 4, border: 'none', cursor: 'pointer', fontSize: 12, fontWeight: 600, background: ui.department === d.id ? d.badgeColor : '#334155', color: '#ffffff' }}
                >
                  {d.icon} {d.name}
                </button>
              ))}
            </div>
            {!isEducatorObserver && (
              <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center' }}>
                <span style={{ fontSize: 12, color: '#38bdf8', fontWeight: 700 }}>Clinical Presentation:</span>
                <button onClick={() => setPathology('respiratory')} style={{ padding: '3px 8px', background: '#0284c7', color: '#fff', border: 'none', borderRadius: 4, cursor: 'pointer', fontSize: 12 }}>🫁 Severe Pneumonia / Sepsis</button>
                <button onClick={() => setPathology('trauma')} style={{ padding: '3px 8px', background: '#dc2626', color: '#fff', border: 'none', borderRadius: 4, cursor: 'pointer', fontSize: 12 }}>💥 Road Trauma</button>
                <button onClick={() => setPathology('burn')} style={{ padding: '3px 8px', background: '#ea580c', color: '#fff', border: 'none', borderRadius: 4, cursor: 'pointer', fontSize: 12 }}>🔥 Thermal Burns</button>
                <button onClick={() => setPathology('malaria')} style={{ padding: '3px 8px', background: '#d97706', color: '#fff', border: 'none', borderRadius: 4, cursor: 'pointer', fontSize: 12 }}>🦟 Malaria Rigors</button>
                <button onClick={() => setPathology('vomit')} style={{ padding: '3px 8px', background: '#65a30d', color: '#fff', border: 'none', borderRadius: 4, cursor: 'pointer', fontSize: 12 }}>🤮 Emesis</button>
              </div>
            )}
          </div>
        )}

        {/* Compact Action & Dialogue Bar */}
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center', marginTop: 2 }}>
          {xr.vr && (
            <button
              onClick={enterVR}
              disabled={ui.inVR}
              style={{ padding: '6px 12px', background: '#3b82f6', color: '#fff', border: 'none', borderRadius: 4, cursor: 'pointer', fontWeight: 600 }}
            >
              {ui.inVR ? 'VR Active' : 'Enter Immersive VR'}
            </button>
          )}
          {!isEducatorObserver && (
            <button
              onClick={startEncounter}
              disabled={ui.busy || ui.page !== 'start'}
              style={{ padding: '6px 14px', background: '#16a34a', color: '#fff', border: 'none', borderRadius: 4, cursor: 'pointer', fontWeight: 700 }}
            >
              Enter Room / Start Encounter
            </button>
          )}
          <label style={{ fontSize: '12px', display: 'flex', alignItems: 'center', gap: 4 }}>
            <span>Patient:</span>
            <select
              aria-label="Patient Appearance"
              value={ui.phenotype}
              onChange={(e) => changePhenotype(e.target.value)}
              style={{ background: '#1e293b', color: '#f8fafc', border: '1px solid #475569', padding: '4px 8px', borderRadius: 4 }}
            >
              {Object.values(PATIENT_PHENOTYPES).map((p) => (
                <option key={p.id} value={p.id}>{p.label}</option>
              ))}
            </select>
          </label>
          <input
            aria-label="Type to the patient"
            placeholder="Talk or command: 'take a deep breath', 'say ah', 'turn head', 'when did it start?'"
            value={text}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && submitText()}
            style={{ flex: 1, minWidth: 240, padding: '6px 10px', borderRadius: 4, border: '1px solid #475569', background: '#1e293b', color: '#f8fafc' }}
          />
          <button
            onClick={submitText}
            disabled={ui.busy || ui.page === 'start' || !text.trim()}
            style={{ padding: '6px 14px', background: '#0284c7', color: '#fff', border: 'none', borderRadius: 4, cursor: 'pointer' }}
          >
            Send
          </button>
          <a href="/" style={{ color: '#80deea', alignSelf: 'center', fontSize: '13px', fontWeight: 600, textDecoration: 'none' }}>
            Exit to Web Portal
          </a>
        </div>
      </section>

      {/* 4 Advanced Clinical Modals */}
      <DefibrillatorModal
        isOpen={isDefibOpen}
        onClose={() => setIsDefibOpen(false)}
        initialRhythm="sinus_tachy"
        onCharge={(energy, sync) => {
          if (eng.current.adapter?.active) {
            eng.current.adapter.useDefibrillator('charge', energy, sync).catch(() => {});
          }
        }}
        onDeliverShock={(energy, sync) => {
          if (eng.current.adapter?.active) {
            eng.current.adapter.useDefibrillator('shock', energy, sync).then((res) => {
              if (res?.state) syncState(res.state);
            }).catch((err) => {
              patch({ error: err.message || 'Defibrillator shock rejected by ALS safety rule.' });
            });
          }
        }}
        onShockDelivered={(info) => {
          if (info.success) {
            patch({ caption: `ROSC ACHIEVED! ${info.energy}J biphasic shock converted rhythm to Sinus Tachycardia. Resuming 2-min CPR.` });
          } else {
            patch({ caption: `INAPPROPRIATE SHOCK on non-shockable rhythm! Continue CPR and administer Adrenaline 1mg IV.` });
          }
        }}
        onLogEvent={(msg) => patch({ caption: msg })}
      />

      <AbgModal
        isOpen={isAbgOpen}
        onClose={() => setIsAbgOpen(false)}
        oxygenActive={ui.oxygenActive}
        onAnalyzeAbg={async (sampleType) => {
          if (eng.current.adapter?.active) {
            try {
              const res = await eng.current.adapter.analyzeAbg(sampleType);
              if (res?.state) syncState(res.state);
              return res;
            } catch (err) {
              patch({ error: err.message || 'ABG analysis failed.' });
              return null;
            }
          }
          return null;
        }}
        onLogEvent={(msg) => patch({ caption: msg })}
      />

      <Ecg12LeadModal
        isOpen={isEcgOpen}
        onClose={() => setIsEcgOpen(false)}
        onAcquireEcg={async (leadMode) => {
          if (eng.current.adapter?.active) {
            try {
              const res = await eng.current.adapter.acquireEcg(leadMode);
              if (res?.state) syncState(res.state);
              return res;
            } catch (err) {
              patch({ error: err.message || 'ECG acquisition failed.' });
              return null;
            }
          }
          return null;
        }}
        onLogEvent={(msg) => patch({ caption: msg })}
      />

      <SbarHandoverModal
        isOpen={isSbarOpen}
        onClose={() => setIsSbarOpen(false)}
        patientData={{ name: 'John Smith', age: 48, memberNo: '492 819 0281' }}
        vitals={ui.vitals || {}}
        oxygenActive={ui.oxygenActive}
        voiceController={eng.current.voice}
        onLogEvent={(msg) => {
          patch({ caption: msg });
          if (eng.current.adapter?.active) {
            eng.current.adapter.submitHandover({
              from_department: ui.department || 'resus',
              to_department: 'icu',
              recipient_role: 'ai_senior_doctor',
              situation: ui.sbar?.situation || 'Acutely unwell patient in Resus Bay requiring senior review.',
              background: ui.sbar?.background || 'Presented with acute cardiorespiratory instability.',
              assessment: ui.sbar?.assessment || `HR ${ui.vitals?.hr || 124}, SpO2 ${ui.vitals?.spo2 || 88}%, RR ${ui.vitals?.rr || 32}.`,
              recommendation: ui.sbar?.recommendation || 'Urgent senior review and HDU/ICU admission.',
              disposition_action: 'transfer',
            }).then((d) => {
              if (d.state) syncState(d.state);
            }).catch(() => { });
          }
        }}
      />

      {/* Bedside Procedural Skills (IV / BVM / 12-Lead ECG) */}
      <BedsideProcedureModal
        isOpen={isProcedureOpen}
        onClose={() => setIsProcedureOpen(false)}
        initialProcedure={activeProcedureKey}
        stethAudio={eng.current.stethAudio}
        onProcedureComplete={(procKey, title) => handleProcedureComplete(procKey, title)}
      />

      {/* WCAG 2.1 AA Accessibility & Seated Mode Configuration Modal */}
      <AccessibilityModal
        isOpen={isAccessibilityOpen}
        onClose={() => setIsAccessibilityOpen(false)}
        settings={accessibilitySettings}
        onUpdateSettings={handleUpdateAccessibilitySettings}
        onSetCameraStance={setCameraStance}
        currentStance={ui.currentStance}
      />
    </div>
  );
}
