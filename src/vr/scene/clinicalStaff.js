import * as THREE from 'three';
import {
  PATIENT_PHENOTYPES,
  NATURAL_UPPER_LID_ANGLE,
  createPatientHeadTexture,
  createAnatomicalHeadGeometry,
  createDetailed3DEye,
  createSculptedEar,
  createSkinBumpTexture,
} from './patientModel.js';
import { makeTexture } from './hospitalTools.js';
import { loadRawGlb } from './assetLoader.js';
import {
  inspectHumanoidGlb,
  fitAndPoseStandingStaff,
  applyBoneOffsetEuler,
  setGlbMorphWeight,
} from '../digitalHuman/humanRetargeter.js';

const mat = (color, rough = 0.72, metal = 0.06) =>
  new THREE.MeshStandardMaterial({ color, roughness: rough, metalness: metal });

// --------------------------------------------------------------------------
// ANATOMICAL CLINICAL STAFF MEMBERS (Ward Nurse, Student Peer, Consultant)
// Uses contoured anatomical geometry & sculpted coaxial faces by default,
// and seamlessly swaps to a rigged photorealistic `.glb` human via loadStaffGlb().
// --------------------------------------------------------------------------
export function createClinicalStaffMember({
  role = 'nurse',
  phenotypeKey = 'black-female',
  name = 'Staff Nurse Amina',
  interactables = [],
} = {}) {
  const group = new THREE.Group();
  const pheno = PATIENT_PHENOTYPES[phenotypeKey] || PATIENT_PHENOTYPES['black-female'];
  const skinBumpTex = createSkinBumpTexture();

  // Container for procedural anatomy (hidden cleanly if a rigged GLB human loads)
  const proceduralBodyRoot = new THREE.Group();
  proceduralBodyRoot.name = `procedural_staff_${role}`;
  group.add(proceduralBodyRoot);

  // Natural PBR Skin Materials (Fast MeshStandardMaterial + shared epidermal bump relief)
  const headTexData = createPatientHeadTexture(phenotypeKey, {
    cyanosis: 0.0,
    diaphoresis: 0.0,
    eyesClosed: false,
  });
  const headSkinMat = new THREE.MeshStandardMaterial({
    map: headTexData.tex,
    bumpMap: skinBumpTex,
    bumpScale: 0.0011,
    roughness: 0.56,
    metalness: 0.02,
  });
  const bodySkinMat = new THREE.MeshStandardMaterial({
    color: new THREE.Color(pheno.skinBase || '#8d5524'),
    bumpMap: skinBumpTex,
    bumpScale: 0.0009,
    roughness: 0.58,
    metalness: 0.02,
  });

  // 1. SCULPTED COAXIAL ANATOMICAL HEAD GROUP (Pivoted at atlanto-occipital joint)
  const head = new THREE.Group();
  head.position.set(0, 1.56, 0.01);
  proceduralBodyRoot.add(head);

  const headMesh = new THREE.Mesh(createAnatomicalHeadGeometry(), headSkinMat);
  headMesh.scale.setScalar(0.95);
  headMesh.castShadow = true;
  headMesh.receiveShadow = true;
  head.add(headMesh);

  // 3D Spherical Eyeballs recessed cleanly inside the sculpted orbital sockets
  const eyeLeft = createDetailed3DEye(false, pheno, bodySkinMat);
  eyeLeft.eyeG.scale.setScalar(0.94);
  eyeLeft.eyeG.position.set(-0.030, 0.016, 0.083);
  head.add(eyeLeft.eyeG);

  const eyeRight = createDetailed3DEye(true, pheno, bodySkinMat);
  eyeRight.eyeG.scale.setScalar(0.94);
  eyeRight.eyeG.position.set(0.030, 0.016, 0.083);
  head.add(eyeRight.eyeG);

  // Sculpted 3D Ears attached cleanly to headGroup
  const earL = createSculptedEar(false, bodySkinMat);
  earL.scale.setScalar(0.92);
  earL.position.set(-0.092, 0.002, -0.006);
  head.add(earL);

  const earR = createSculptedEar(true, bodySkinMat);
  earR.scale.setScalar(0.92);
  earR.position.set(0.092, 0.002, -0.006);
  head.add(earR);

  // Subtle Integrated Speech Jaw & Oral Aperture (No protruding block!)
  const jaw = new THREE.Group();
  jaw.position.set(0, -0.048, 0.091);
  const oralCavity = new THREE.Mesh(
    new THREE.SphereGeometry(0.015, 14, 10),
    new THREE.MeshStandardMaterial({ color: 0x2b0a0e, roughness: 0.9 })
  );
  oralCavity.scale.set(1.45, 0.45, 0.42);
  oralCavity.visible = false;
  jaw.add(oralCavity);
  head.add(jaw);

  // Sculpted Hair Mounted Directly on Head Group (Rotates cleanly with gaze!)
  const hairM = mat(parseInt(pheno.hairColor.replace('#', '0x'), 16), 0.88, 0.04);
  if (pheno.hairStyle === 'braided-updo') {
    const cap = new THREE.Mesh(new THREE.SphereGeometry(0.114, 24, 18, 0, Math.PI * 2, 0, Math.PI * 0.56), hairM);
    cap.scale.set(0.85, 1.08, 0.96);
    cap.position.set(0, 0.018, -0.014);
    cap.castShadow = true;
    head.add(cap);

    const bun = new THREE.Mesh(new THREE.SphereGeometry(0.056, 18, 14), hairM);
    bun.position.set(0, 0.052, -0.102);
    bun.castShadow = true;
    head.add(bun);
  } else if (pheno.hairStyle === 'wavy-shoulder') {
    const cap = new THREE.Mesh(new THREE.SphereGeometry(0.116, 24, 18, 0, Math.PI * 2, 0, Math.PI * 0.62), hairM);
    cap.scale.set(0.88, 1.08, 0.98);
    cap.position.set(0, 0.018, -0.016);
    cap.castShadow = true;
    head.add(cap);

    const backDrape = new THREE.Mesh(new THREE.CylinderGeometry(0.095, 0.112, 0.17, 18, 1, false, Math.PI * 0.4, Math.PI * 1.2), hairM);
    backDrape.position.set(0, -0.055, -0.036);
    backDrape.castShadow = true;
    head.add(backDrape);
  } else {
    const crop = new THREE.Mesh(new THREE.SphereGeometry(0.112, 24, 18, 0, Math.PI * 2, 0, Math.PI * 0.54), hairM);
    crop.scale.set(0.85, 1.06, 0.96);
    crop.position.set(0, 0.016, -0.012);
    crop.castShadow = true;
    head.add(crop);
  }

  // Consultant Spectacles (Gold Wire Frames seated on nasal bridge with temples to ears)
  if (role === 'consultant') {
    const glassesGroup = new THREE.Group();
    const frameMat = mat(0xd4af37, 0.25, 0.88);
    const lensMat = new THREE.MeshStandardMaterial({
      color: 0xffffff,
      roughness: 0.08,
      metalness: 0.1,
      transparent: true,
      opacity: 0.22,
    });
    [-0.032, 0.032].forEach((gx) => {
      const rim = new THREE.Mesh(new THREE.TorusGeometry(0.017, 0.0018, 10, 20), frameMat);
      rim.position.set(gx, 0.017, 0.106);
      glassesGroup.add(rim);
      const lens = new THREE.Mesh(new THREE.CircleGeometry(0.016, 18), lensMat);
      lens.position.set(gx, 0.017, 0.106);
      glassesGroup.add(lens);

      // Temple arm back toward ear
      const temple = new THREE.Mesh(new THREE.CylinderGeometry(0.0014, 0.0014, 0.105, 8), frameMat);
      temple.rotation.x = Math.PI / 2;
      temple.position.set(gx < 0 ? -0.052 : 0.052, 0.018, 0.054);
      glassesGroup.add(temple);
    });
    const bridge = new THREE.Mesh(new THREE.CylinderGeometry(0.0014, 0.0014, 0.018, 8), frameMat);
    bridge.rotation.z = Math.PI / 2;
    bridge.position.set(0, 0.020, 0.107);
    glassesGroup.add(bridge);
    head.add(glassesGroup);
  }

  // 2. CONTOURED NECK, CLAVICLE COLLAR & ANATOMICAL TORSO
  const neck = new THREE.Mesh(new THREE.CylinderGeometry(0.044, 0.054, 0.12, 20), bodySkinMat);
  neck.position.set(0, 1.435, 0.004);
  neck.castShadow = true;
  proceduralBodyRoot.add(neck);

  // Subtle exposed V-neck clavicle skin wedge
  const vNeckSkin = new THREE.Mesh(new THREE.CylinderGeometry(0.068, 0.042, 0.09, 16), bodySkinMat);
  vNeckSkin.scale.set(1.05, 1.0, 0.65);
  vNeckSkin.position.set(0, 1.355, 0.048);
  proceduralBodyRoot.add(vNeckSkin);

  let scrubColor = 0x0369a1; // Clinical royal teal-blue scrubs (Nurse)
  let badgeTitle = 'STAFF NURSE';
  let badgeColor = '#0284c7';
  const isFemale = pheno.sex === 'female';

  if (role === 'student') {
    scrubColor = 0x047857; // Emerald medical student scrubs
    badgeTitle = 'STUDENT DOCTOR';
    badgeColor = '#059669';
  } else if (role === 'consultant') {
    scrubColor = 0x1e293b; // Deep navy consultant scrub beneath tailored white coat
    badgeTitle = 'CONSULTANT PHYSICIAN';
    badgeColor = '#b91c1c';
  }

  const scrubMat = mat(scrubColor, 0.86, 0.03);
  const torsoGroup = new THREE.Group();
  torsoGroup.position.set(0, 1.13, 0);
  proceduralBodyRoot.add(torsoGroup);

  // Contoured Upper Ribcage / Chest
  const chestTopR = isFemale ? 0.150 : 0.168;
  const waistR = isFemale ? 0.122 : 0.144;
  const hipR = isFemale ? 0.154 : 0.150;

  const upperTorso = new THREE.Mesh(new THREE.CylinderGeometry(chestTopR, waistR, 0.34, 24), scrubMat);
  upperTorso.scale.set(1.16, 1.0, 0.72);
  upperTorso.position.set(0, 0.09, 0);
  upperTorso.castShadow = true;
  upperTorso.receiveShadow = true;
  torsoGroup.add(upperTorso);

  // Contoured Lower Waist / Scrub Tunic Skirt
  const lowerTorso = new THREE.Mesh(new THREE.CylinderGeometry(waistR, hipR, 0.28, 24), scrubMat);
  lowerTorso.scale.set(1.14, 1.0, 0.76);
  lowerTorso.position.set(0, -0.20, 0);
  lowerTorso.castShadow = true;
  lowerTorso.receiveShadow = true;
  torsoGroup.add(lowerTorso);

  // Rounded Trapezius / Shoulder Yoke bridging neck & deltoids
  const shoulderYoke = new THREE.Mesh(new THREE.SphereGeometry(0.155, 22, 16), scrubMat);
  shoulderYoke.scale.set(1.36, 0.42, 0.72);
  shoulderYoke.position.set(0, 0.24, -0.005);
  shoulderYoke.castShadow = true;
  torsoGroup.add(shoulderYoke);

  // Consultant Tailored Open White Lab Coat (Contoured panels + lapels + mid-thigh coat skirt)
  if (role === 'consultant') {
    const coatMat = mat(0xf8fafc, 0.78, 0.03);

    // Back & side coat torso wrap (open down front center to show dark scrubs & stethoscope)
    const coatUpper = new THREE.Mesh(
      new THREE.CylinderGeometry(chestTopR + 0.014, waistR + 0.016, 0.36, 24, 1, false, Math.PI * 0.22, Math.PI * 1.56),
      coatMat
    );
    coatUpper.scale.set(1.18, 1.0, 0.78);
    coatUpper.position.set(0, 0.08, -0.004);
    coatUpper.castShadow = true;
    coatUpper.receiveShadow = true;
    torsoGroup.add(coatUpper);

    const coatSkirt = new THREE.Mesh(
      new THREE.CylinderGeometry(waistR + 0.018, hipR + 0.035, 0.46, 24, 1, false, Math.PI * 0.16, Math.PI * 1.68),
      coatMat
    );
    coatSkirt.scale.set(1.18, 1.0, 0.80);
    coatSkirt.position.set(0, -0.30, -0.004);
    coatSkirt.castShadow = true;
    coatSkirt.receiveShadow = true;
    torsoGroup.add(coatSkirt);

    // Tailored collar lapels (left & right)
    [-0.075, 0.075].forEach((lx) => {
      const lapel = new THREE.Mesh(new THREE.CylinderGeometry(0.018, 0.028, 0.24, 10), coatMat);
      lapel.scale.set(1.2, 1.0, 0.35);
      lapel.position.set(lx, 0.14, 0.112);
      lapel.rotation.z = lx < 0 ? -0.14 : 0.14;
      torsoGroup.add(lapel);
    });
  }

  // 3. IDENTIFICATION BADGE & LANYARD
  const badgeTex = makeTexture(256, 160, (ctx) => {
    ctx.fillStyle = '#ffffff';
    ctx.fillRect(0, 0, 256, 160);
    ctx.fillStyle = badgeColor;
    ctx.fillRect(0, 0, 256, 36);

    ctx.fillStyle = '#ffffff';
    ctx.font = 'bold 16px sans-serif';
    ctx.fillText('UNIVERSITY TEACHING HOSPITAL', 12, 24);

    ctx.fillStyle = '#cbd5e1';
    ctx.fillRect(16, 48, 64, 80);
    ctx.fillStyle = '#475569';
    ctx.font = '10px sans-serif';
    ctx.fillText('STAFF ID', 26, 94);

    ctx.fillStyle = '#0f172a';
    ctx.font = 'bold 15px sans-serif';
    ctx.fillText(name, 90, 72);
    ctx.fillStyle = badgeColor;
    ctx.font = 'bold 13px sans-serif';
    ctx.fillText(badgeTitle, 90, 96);
    ctx.fillStyle = '#64748b';
    ctx.font = '11px sans-serif';
    ctx.fillText('ID: 2026-MED-4092', 90, 118);
  });

  const badge = new THREE.Mesh(
    new THREE.PlaneGeometry(0.082, 0.054),
    new THREE.MeshBasicMaterial({ map: badgeTex })
  );
  badge.position.set(0.092, 0.13, 0.122);
  badge.rotation.y = 0.18;
  torsoGroup.add(badge);

  const lanyardCurve = new THREE.CatmullRomCurve3([
    new THREE.Vector3(-0.058, 0.29, 0.015),
    new THREE.Vector3(-0.032, 0.18, 0.115),
    new THREE.Vector3(0.084, 0.15, 0.122),
    new THREE.Vector3(0.058, 0.29, 0.015),
  ]);
  const lanyard = new THREE.Mesh(
    new THREE.TubeGeometry(lanyardCurve, 18, 0.0028, 8, false),
    mat(0x1d4ed8, 0.8, 0.05)
  );
  torsoGroup.add(lanyard);

  if (role === 'nurse') {
    const fobWatch = new THREE.Mesh(new THREE.CylinderGeometry(0.012, 0.012, 0.005, 16), mat(0xe2e8f0, 0.2, 0.9));
    fobWatch.rotation.x = Math.PI / 2;
    fobWatch.position.set(-0.095, 0.14, 0.12);
    torsoGroup.add(fobWatch);
  }

  if (role === 'consultant') {
    const stethCurve = new THREE.CatmullRomCurve3([
      new THREE.Vector3(-0.068, 0.28, -0.01),
      new THREE.Vector3(-0.088, 0.22, 0.085),
      new THREE.Vector3(-0.052, 0.07, 0.124),
      new THREE.Vector3(0.00, 0.02, 0.132),
      new THREE.Vector3(0.052, 0.07, 0.124),
      new THREE.Vector3(0.088, 0.22, 0.085),
      new THREE.Vector3(0.068, 0.28, -0.01),
    ]);
    const stethTube = new THREE.Mesh(
      new THREE.TubeGeometry(stethCurve, 22, 0.0048, 8, false),
      mat(0x0f172a, 0.4, 0.2)
    );
    torsoGroup.add(stethTube);

    const bell = new THREE.Mesh(new THREE.CylinderGeometry(0.015, 0.015, 0.008, 16), mat(0xe2e8f0, 0.12, 0.95));
    bell.rotation.x = Math.PI / 2;
    bell.position.set(0, 0.01, 0.136);
    torsoGroup.add(bell);
  }

  // 4. CONTOURED ARMS, DELTOIDS, ELBOWS & ANATOMICAL HANDS
  const sleeveMat = role === 'consultant' ? mat(0xf8fafc, 0.78, 0.03) : scrubMat;
  const shoulderX = isFemale ? 0.205 : 0.225;
  [-1, 1].forEach((side) => {
    const ax = side * shoulderX;
    const armRoot = new THREE.Group();
    armRoot.position.set(ax, 1.35, 0.0);

    // Deltoid shoulder cap
    const deltoid = new THREE.Mesh(new THREE.SphereGeometry(0.056, 16, 14), sleeveMat);
    deltoid.scale.set(0.95, 1.05, 0.95);
    deltoid.castShadow = true;
    armRoot.add(deltoid);

    // Upper arm sleeve
    const upperLen = role === 'consultant' ? 0.30 : 0.25;
    const upperArm = new THREE.Mesh(new THREE.CylinderGeometry(0.048, 0.041, upperLen, 16), sleeveMat);
    upperArm.position.set(side * 0.012, -upperLen * 0.5, 0.005);
    upperArm.rotation.z = side * 0.06;
    upperArm.castShadow = true;
    armRoot.add(upperArm);

    // Forearm (long white coat sleeve for consultant, bare anatomical forearm for nurse/student)
    const foreMat = role === 'consultant' ? sleeveMat : bodySkinMat;
    const forearm = new THREE.Mesh(new THREE.CylinderGeometry(0.038, 0.029, 0.26, 16), foreMat);
    const holdingClipboard = role === 'student';
    forearm.position.set(
      side * 0.018,
      holdingClipboard ? -0.34 : -0.38,
      holdingClipboard ? 0.10 : 0.042
    );
    forearm.rotation.x = holdingClipboard ? -0.78 : -0.22;
    forearm.rotation.z = holdingClipboard ? -side * 0.18 : 0;
    forearm.castShadow = true;
    armRoot.add(forearm);

    // Rounded anatomical palm & tapered fingers (no boxy mittens)
    const palm = new THREE.Mesh(new THREE.SphereGeometry(0.028, 14, 12), bodySkinMat);
    palm.scale.set(0.85, 1.35, 0.55);
    palm.position.set(
      holdingClipboard ? side * -0.02 : side * 0.022,
      holdingClipboard ? -0.40 : -0.53,
      holdingClipboard ? 0.20 : 0.075
    );
    palm.castShadow = true;
    armRoot.add(palm);

    proceduralBodyRoot.add(armRoot);
  });

  // Clinical Clipboard held by Student Peer
  if (role === 'student') {
    const clipBoard = new THREE.Mesh(new THREE.BoxGeometry(0.20, 0.27, 0.009), mat(0x78350f, 0.7, 0.1));
    clipBoard.position.set(0, 0.99, 0.22);
    clipBoard.rotation.x = -0.52;
    clipBoard.castShadow = true;
    proceduralBodyRoot.add(clipBoard);

    const chartPaperTex = makeTexture(256, 320, (ctx) => {
      ctx.fillStyle = '#ffffff';
      ctx.fillRect(0, 0, 256, 320);
      ctx.fillStyle = '#0284c7';
      ctx.fillRect(0, 0, 256, 28);
      ctx.fillStyle = '#ffffff';
      ctx.font = 'bold 14px sans-serif';
      ctx.fillText('CLINICAL ADMISSION NOTE', 10, 20);
      ctx.fillStyle = '#0f172a';
      ctx.font = '12px monospace';
      ctx.fillText('Pt: Unstable Respiratory', 10, 50);
      ctx.fillText('SpO2: 88% room air', 10, 75);
      ctx.fillText('Action: ABCDE assessment', 10, 100);
      ctx.fillText('Order: High-flow O2 mask', 10, 125);
    });
    const paper = new THREE.Mesh(new THREE.PlaneGeometry(0.18, 0.245), new THREE.MeshBasicMaterial({ map: chartPaperTex }));
    paper.position.set(0, 0.993, 0.226);
    paper.rotation.x = -0.52;
    proceduralBodyRoot.add(paper);
  }

  // 5. CONTOURED SCRUB TROUSERS & ROUNDED HOSPITAL CLOGS
  const pantsM = mat(scrubColor, 0.88, 0.03);
  const shoeMat = mat(role === 'consultant' ? 0x1e293b : 0xf1f5f9, 0.45, 0.08);
  [-0.095, 0.095].forEach((lx) => {
    const thigh = new THREE.Mesh(new THREE.CylinderGeometry(0.078, 0.062, 0.44, 16), pantsM);
    thigh.position.set(lx, 0.65, 0);
    thigh.castShadow = true;
    proceduralBodyRoot.add(thigh);

    const calf = new THREE.Mesh(new THREE.CylinderGeometry(0.060, 0.044, 0.42, 16), pantsM);
    calf.position.set(lx, 0.24, -0.005);
    calf.castShadow = true;
    proceduralBodyRoot.add(calf);

    // Contoured rounded hospital clog (capsule-like silhouette)
    const shoe = new THREE.Mesh(new THREE.SphereGeometry(0.062, 16, 12), shoeMat);
    shoe.scale.set(0.75, 0.56, 1.72);
    shoe.position.set(lx, 0.036, 0.038);
    shoe.castShadow = true;
    shoe.receiveShadow = true;
    proceduralBodyRoot.add(shoe);
  });

  // Interactable hit proxy (always stays active whether procedural or GLB human is rendered)
  const hitProxy = new THREE.Mesh(
    new THREE.CylinderGeometry(0.22, 0.18, 1.55, 12),
    new THREE.MeshBasicMaterial({ visible: false })
  );
  hitProxy.position.set(0, 0.92, 0);
  hitProxy.userData = {
    action: `staff:${role}`,
    label: `${name} (${badgeTitle}) — Tap to consult or request task`,
  };
  group.add(hitProxy);
  interactables.push(hitProxy);

  // Optional rigged photorealistic GLB staff state
  let glbScene = null;
  let glbRigInfo = null;
  let isRiggedGlbAsset = false;

  const loadStaffGlb = async (url) => {
    if (!url) return false;
    try {
      const loaded = await loadRawGlb(url);
      if (!loaded?.scene) return false;
      if (glbScene && glbScene.parent === group) {
        group.remove(glbScene);
      }
      glbScene = loaded.scene;
      glbRigInfo = inspectHumanoidGlb(glbScene);
      fitAndPoseStandingStaff(glbScene, glbRigInfo, {
        targetHeight: isFemale ? 1.67 : 1.76,
      });
      group.add(glbScene);
      proceduralBodyRoot.visible = false;
      isRiggedGlbAsset = true;
      return true;
    } catch (err) {
      console.warn(`[ClinicalStaff] Could not load staff GLB (${url}); keeping anatomical rig.`, err);
      return false;
    }
  };

  // Subtle idle breathing, natural eye blinking & cervical gaze tracking
  let breathPhase = Math.random() * Math.PI * 2;
  let blinkTimer = 1.5 + Math.random() * 3.5;
  let isSpeaking = false;
  let talkPhase = 0;
  let currentHeadYaw = 0;
  let targetHeadYaw = 0;
  let currentHeadPitch = 0;
  let targetHeadPitch = 0;

  const setSpeaking = (speaking) => {
    isSpeaking = !!speaking;
    if (!isSpeaking) talkPhase = 0;
  };

  const tempVec = new THREE.Vector3();
  const update = (delta = 0.016, playerPos = null) => {
    breathPhase += delta * 1.45;
    const dy = Math.sin(breathPhase) * 0.0028;

    // Head orientation tracking toward bedside learner
    if (playerPos) {
      group.worldToLocal(tempVec.copy(playerPos));
      const dist = tempVec.length();
      if (dist < 4.2) {
        const desiredYaw = Math.atan2(tempVec.x, tempVec.z);
        targetHeadYaw = Math.max(-0.85, Math.min(0.85, desiredYaw));
        const desiredPitch = -Math.atan2(tempVec.y - 1.56, Math.sqrt(tempVec.x * tempVec.x + tempVec.z * tempVec.z));
        targetHeadPitch = Math.max(-0.32, Math.min(0.32, desiredPitch));
      } else {
        targetHeadYaw = 0;
        targetHeadPitch = 0;
      }
    }

    const lerpSpeed = isSpeaking ? 0.12 : 0.06;
    currentHeadYaw += (targetHeadYaw - currentHeadYaw) * lerpSpeed;
    currentHeadPitch += (targetHeadPitch - currentHeadPitch) * lerpSpeed;

    // Natural spontaneous eye blink (~every 3.5–5.5s)
    blinkTimer -= delta;
    let blinkWeight = 0;
    if (blinkTimer <= 0) {
      blinkWeight = blinkTimer > -0.14 ? Math.sin(((0 - blinkTimer) / 0.14) * Math.PI) : 0;
      if (blinkTimer <= -0.15) {
        blinkTimer = 3.2 + Math.random() * 2.8;
      }
    }

    if (isRiggedGlbAsset && glbRigInfo) {
      if (glbRigInfo.bones.head) {
        const nod = isSpeaking ? Math.sin(talkPhase * 0.6) * 0.025 : 0;
        applyBoneOffsetEuler(glbRigInfo, 'head', currentHeadPitch + nod, currentHeadYaw, 0);
      }
      if (glbRigInfo.bones.spine2 || glbRigInfo.bones.spine1) {
        const slot = glbRigInfo.bones.spine2 ? 'spine2' : 'spine1';
        applyBoneOffsetEuler(glbRigInfo, slot, dy * 3.5, 0, 0);
      }
      setGlbMorphWeight(glbRigInfo.morphMeshes, 'eyeBlinkLeft', blinkWeight);
      setGlbMorphWeight(glbRigInfo.morphMeshes, 'eyeBlinkRight', blinkWeight);
      if (isSpeaking) {
        talkPhase += delta * 14;
        const open = Math.abs(Math.sin(talkPhase)) * 0.55;
        setGlbMorphWeight(glbRigInfo.morphMeshes, 'jawOpen', open);
        setGlbMorphWeight(glbRigInfo.morphMeshes, 'viseme_aa', open);
      } else {
        setGlbMorphWeight(glbRigInfo.morphMeshes, 'jawOpen', 0);
        setGlbMorphWeight(glbRigInfo.morphMeshes, 'viseme_aa', 0);
      }
      return;
    }

    // Procedural anatomical staff animation
    torsoGroup.scale.set(1 + dy * 1.8, 1 + dy * 0.9, 1 + dy * 2.6);
    head.position.y = 1.56 + dy;
    head.rotation.y = currentHeadYaw;
    head.rotation.x = currentHeadPitch;

    const lidAngle = NATURAL_UPPER_LID_ANGLE + blinkWeight * 0.62;
    if (eyeLeft?.upperLid) eyeLeft.upperLid.rotation.x = lidAngle;
    if (eyeRight?.upperLid) eyeRight.upperLid.rotation.x = lidAngle;

    if (isSpeaking) {
      talkPhase += delta * 14;
      const jawMotion = Math.abs(Math.sin(talkPhase)) * 0.016;
      jaw.position.y = -0.048 - jawMotion * 0.6;
      oralCavity.visible = jawMotion > 0.004;
      oralCavity.scale.y = 0.35 + jawMotion * 24;
      head.rotation.x += Math.sin(talkPhase * 0.6) * 0.022;
    } else {
      jaw.position.y += (-0.048 - jaw.position.y) * 0.2;
      oralCavity.visible = false;
    }
  };

  return {
    group,
    head,
    jaw,
    update,
    setSpeaking,
    loadStaffGlb,
    get isRiggedGlbAsset() {
      return isRiggedGlbAsset;
    },
    name,
    role,
  };
}
