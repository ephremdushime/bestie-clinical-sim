import * as THREE from 'three';
import { DigitalHumanController } from '../digitalHuman/DigitalHumanController.js';

function createCanvasElement(width = 1024, height = 1024) {
  if (typeof document !== 'undefined' && typeof document.createElement === 'function') {
    const c = document.createElement('canvas');
    c.width = width;
    c.height = height;
    return c;
  }
  const noopGrad = { addColorStop: () => {} };
  const noopCtx = new Proxy(
    {},
    {
      get(_target, prop) {
        if (prop === 'createLinearGradient' || prop === 'createRadialGradient') {
          return () => noopGrad;
        }
        return () => {};
      },
      set() {
        return true;
      },
    }
  );
  return {
    width,
    height,
    getContext: () => noopCtx,
  };
}

// ============================================================================
// BESTIE CLINICAL SIM — REALISTIC ANATOMICAL VIRTUAL PATIENT
// High-fidelity human anatomical mesh with articulated jaw, expressive eyes,
// diverse demographic phenotypes (Fitzpatrick I-VI), realistic hospital gown,
// continuous contoured limbs, and physical clinical compliance.
// ============================================================================

export const PATIENT_PHENOTYPES = {
  'black-male': {
    id: 'black-male',
    label: 'Adult Black Man (Fitzpatrick V-VI)',
    skinBase: '#3a2118',
    skinHighlight: '#553325',
    skinShadow: '#22130e',
    lipColor: '#532f26',
    lipCyanotic: '#2f272c',
    eyeColor: '#241407',
    hairColor: '#0a0807',
    hairStyle: 'fade-crop',
    browColor: '#0e0b09',
    sex: 'male',
  },
  'white-male': {
    id: 'white-male',
    label: 'Adult White Man (Fitzpatrick II-III)',
    skinBase: '#d8af95',
    skinHighlight: '#edd0bd',
    skinShadow: '#a67d64',
    lipColor: '#b56868',
    lipCyanotic: '#5d6f8f',
    eyeColor: '#2a4d69',
    hairColor: '#291b16',
    hairStyle: 'textured-crop',
    browColor: '#221711',
    sex: 'male',
  },
  'black-female': {
    id: 'black-female',
    label: 'Adult Black Woman (Fitzpatrick V)',
    skinBase: '#46291d',
    skinHighlight: '#5e3829',
    skinShadow: '#2b170f',
    lipColor: '#5c332b',
    lipCyanotic: '#332a2e',
    eyeColor: '#1f1005',
    hairColor: '#0b0807',
    hairStyle: 'styled-updo',
    browColor: '#100c0a',
    sex: 'female',
  },
  'white-female': {
    id: 'white-female',
    label: 'Adult White Woman (Fitzpatrick II)',
    skinBase: '#e2beaa',
    skinHighlight: '#f5ded0',
    skinShadow: '#b0846c',
    lipColor: '#c46f73',
    lipCyanotic: '#657896',
    eyeColor: '#36614a',
    hairColor: '#3d2417',
    hairStyle: 'wavy-shoulder',
    browColor: '#2c1910',
    sex: 'female',
  },
};

// Procedural Organic Hospital Gown PBR Texture
function createHospitalGownTexture() {
  const canvas = createCanvasElement(1024, 1024);
  const ctx = canvas.getContext('2d');

  // Hospital sanitised pale seafoam / slate cyan
  ctx.fillStyle = '#68b1c4';
  ctx.fillRect(0, 0, 1024, 1024);

  // Micro-woven textile interlacing
  ctx.fillStyle = 'rgba(255, 255, 255, 0.07)';
  for (let y = 0; y < 1024; y += 4) {
    ctx.fillRect(0, y, 1024, 1.5);
  }
  for (let x = 0; x < 1024; x += 4) {
    ctx.fillRect(x, 0, 1.5, 1024);
  }

  // Authentic printed diamond-snowflake medical hospital motif
  ctx.fillStyle = '#ffffff';
  for (let x = 24; x < 1024; x += 48) {
    for (let y = 24; y < 1024; y += 48) {
      // Small geometric medical cross
      ctx.fillRect(x - 1.5, y - 6, 3, 12);
      ctx.fillRect(x - 6, y - 1.5, 12, 3);
      // Delicate perimeter dots
      ctx.fillRect(x - 5, y - 5, 2, 2);
      ctx.fillRect(x + 3, y - 5, 2, 2);
      ctx.fillRect(x - 5, y + 3, 2, 2);
      ctx.fillRect(x + 3, y + 3, 2, 2);
    }
  }

  // Realistic fabric drape crease shading
  for (let y = 60; y < 1024; y += 120) {
    const fGrad = ctx.createLinearGradient(0, y, 0, y + 60);
    fGrad.addColorStop(0, 'rgba(0, 0, 0, 0.12)');
    fGrad.addColorStop(0.5, 'rgba(255, 255, 255, 0.05)');
    fGrad.addColorStop(1, 'rgba(0, 0, 0, 0.0)');
    ctx.fillStyle = fGrad;
    ctx.fillRect(0, y, 1024, 60);
  }

  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.wrapS = THREE.RepeatWrapping;
  tex.wrapT = THREE.RepeatWrapping;
  tex.repeat.set(2, 2);
  tex.anisotropy = 4;
  return tex;
}

// Procedural Sanitized Hospital Bed Linens Texture
function createHospitalBeddingTexture() {
  const canvas = createCanvasElement(1024, 1024);
  const ctx = canvas.getContext('2d');

  // Sanitary crisp off-white hospital cotton
  ctx.fillStyle = '#f8fafc';
  ctx.fillRect(0, 0, 1024, 1024);

  // Subtle cotton fibre noise
  ctx.fillStyle = 'rgba(148, 163, 184, 0.08)';
  for (let i = 0; i < 8000; i++) {
    ctx.fillRect(Math.random() * 1024, Math.random() * 1024, 1.5, 1.5);
  }

  // Turned-down top sheet border with stitched hemline
  ctx.fillStyle = '#e2e8f0';
  ctx.fillRect(0, 0, 1024, 90);
  ctx.strokeStyle = '#94a3b8';
  ctx.lineWidth = 2.5;
  ctx.strokeRect(10, 10, 1004, 70);

  // Realistic natural fabric folds
  for (let y = 120; y < 1024; y += 140) {
    const foldGrad = ctx.createLinearGradient(0, y, 0, y + 80);
    foldGrad.addColorStop(0, 'rgba(100, 116, 139, 0.09)');
    foldGrad.addColorStop(0.4, 'rgba(255, 255, 255, 0.1)');
    foldGrad.addColorStop(1, 'rgba(100, 116, 139, 0.0)');
    ctx.fillStyle = foldGrad;
    ctx.fillRect(0, y, 1024, 80);
  }

  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = 4;
  return tex;
}

// High-Resolution Anatomical Facial Skin Texture (aligned coaxially with +Z sculpted head;
// 3D eyeballs, eyelids, and sculpted brows sit inside the shaded orbital sockets)
export function createPatientHeadTexture(phenotypeKey = 'black-male', {
  cyanosis = 0.0,
  diaphoresis = 0.0,
  eyesClosed = false,
  sootLevel = 0.0,
  woundLevel = 0.0,
  mouthOpen = false,
  pupilRadius = 11,
  icterus = 0.0,
  flushLevel = 0.0,
  pallorLevel = 0.0,
} = {}) {
  const p = PATIENT_PHENOTYPES[phenotypeKey] || PATIENT_PHENOTYPES['black-male'];
  const canvas = createCanvasElement(1024, 1024);
  const ctx = canvas.getContext('2d');

  // 1. Multi-zone warm human skin base with natural cranial shading (forehead/cheeks warmer, temples/jaw softly shaded)
  const baseTone = pallorLevel > 0.25 ? '#9aa5b1' : p.skinBase;
  const hiTone = pallorLevel > 0.25 ? '#c6cfd9' : p.skinHighlight;
  const shTone = p.skinShadow;

  ctx.fillStyle = baseTone;
  ctx.fillRect(0, 0, 1024, 1024);

  const bgGrad = ctx.createRadialGradient(512, 468, 70, 512, 512, 470);
  bgGrad.addColorStop(0, hiTone);
  bgGrad.addColorStop(0.55, baseTone);
  bgGrad.addColorStop(1, shTone);
  ctx.fillStyle = bgGrad;
  ctx.fillRect(0, 0, 1024, 1024);

  // Subtle natural cheek & forehead warmth (subsurface hemoglobin glow)
  const cheekWarmth = ctx.createRadialGradient(388, 535, 10, 388, 535, 92);
  cheekWarmth.addColorStop(0, 'rgba(180, 62, 52, 0.14)');
  cheekWarmth.addColorStop(1, 'rgba(180, 62, 52, 0)');
  ctx.fillStyle = cheekWarmth;
  ctx.fillRect(280, 430, 220, 210);

  const cheekWarmthR = ctx.createRadialGradient(636, 535, 10, 636, 535, 92);
  cheekWarmthR.addColorStop(0, 'rgba(180, 62, 52, 0.14)');
  cheekWarmthR.addColorStop(1, 'rgba(180, 62, 52, 0)');
  ctx.fillStyle = cheekWarmthR;
  ctx.fillRect(524, 430, 220, 210);

  // Fine deterministic epidermal pore & skin grain (no jarring random flicker between updates)
  ctx.fillStyle = 'rgba(0, 0, 0, 0.028)';
  for (let i = 0; i < 2600; i++) {
    const px = ((i * 397) % 1024);
    const py = ((i * 613) % 1024);
    ctx.fillRect(px, py, 2, 2);
  }
  ctx.fillStyle = 'rgba(255, 255, 255, 0.018)';
  for (let i = 0; i < 1400; i++) {
    const px = ((i * 521 + 19) % 1024);
    const py = ((i * 277 + 43) % 1024);
    ctx.fillRect(px, py, 1.5, 1.5);
  }

  // 2. Diaphoresis (Forehead cold sweats & fever sheen)
  if (diaphoresis > 0.15) {
    const sweatGrad = ctx.createRadialGradient(512, 315, 20, 512, 315, 185);
    sweatGrad.addColorStop(0, `rgba(255, 255, 255, ${Math.min(0.28, diaphoresis * 0.24)})`);
    sweatGrad.addColorStop(1, 'rgba(255, 255, 255, 0)');
    ctx.fillStyle = sweatGrad;
    ctx.fillRect(310, 210, 404, 210);

    ctx.fillStyle = 'rgba(255, 255, 255, 0.55)';
    for (let i = 0; i < 28; i++) {
      const sx = 370 + ((i * 97) % 284);
      const sy = 250 + ((i * 53) % 105);
      ctx.beginPath();
      ctx.arc(sx, sy, 1.6 + (i % 3) * 0.6, 0, Math.PI * 2);
      ctx.fill();
    }
  }

  // 2b. Inhalation Soot Deposits
  if (sootLevel > 0.1) {
    const sootG = ctx.createRadialGradient(512, 575, 15, 512, 575, 130);
    sootG.addColorStop(0, `rgba(18, 18, 20, ${Math.min(0.85, sootLevel * 0.85)})`);
    sootG.addColorStop(1, 'rgba(18, 18, 20, 0)');
    ctx.fillStyle = sootG;
    ctx.fillRect(360, 440, 304, 260);
  }

  // 2c. Traumatic Contusion / Laceration
  if (woundLevel > 0.1) {
    ctx.fillStyle = 'rgba(67, 10, 36, 0.72)';
    ctx.beginPath();
    ctx.ellipse(390, 350, 62, 34, 0.35, 0, Math.PI * 2);
    ctx.fill();
    ctx.strokeStyle = '#450a0a';
    ctx.lineWidth = 6;
    ctx.beginPath();
    ctx.moveTo(362, 340);
    ctx.lineTo(418, 362);
    ctx.stroke();
  }

  // 2d. Febrile Erythematous Malar Flush (Pyrexia)
  if (flushLevel > 0.15) {
    const flushAlpha = Math.min(0.36, flushLevel * 0.34);
    [392, 632].forEach((cx) => {
      const fg = ctx.createRadialGradient(cx, 532, 12, cx, 532, 86);
      fg.addColorStop(0, `rgba(220, 56, 56, ${flushAlpha})`);
      fg.addColorStop(1, 'rgba(220, 56, 56, 0)');
      ctx.fillStyle = fg;
      ctx.fillRect(cx - 90, 440, 180, 180);
    });
  }

  // 3. Soft Orbital Socket Ambient Occlusion Shading (Frames the real 3D eyeballs cleanly)
  [444, 580].forEach((cx) => {
    const orbitGrad = ctx.createRadialGradient(cx, 446, 8, cx, 446, 54);
    orbitGrad.addColorStop(0, 'rgba(12, 8, 6, 0.42)');
    orbitGrad.addColorStop(0.55, 'rgba(18, 11, 8, 0.18)');
    orbitGrad.addColorStop(1, 'rgba(18, 11, 8, 0)');
    ctx.fillStyle = orbitGrad;
    ctx.fillRect(cx - 58, 388, 116, 116);

    // Subtle tear-trough & upper eyelid fold
    ctx.strokeStyle = 'rgba(15, 9, 7, 0.24)';
    ctx.lineWidth = 3;
    ctx.beginPath();
    ctx.arc(cx, 442, 36, Math.PI * 1.18, Math.PI * 1.82);
    ctx.stroke();

    if (icterus > 0.2) {
      ctx.fillStyle = `rgba(250, 204, 21, ${Math.min(0.28, icterus * 0.32)})`;
      ctx.beginPath();
      ctx.ellipse(cx, 448, 28, 14, 0, 0, Math.PI * 2);
      ctx.fill();
    }
  });

  // 4. Feathered Hairline & Subtle Brow Shadow
  ctx.fillStyle = p.browColor;
  ctx.globalAlpha = 0.72;
  ctx.beginPath();
  ctx.moveTo(398, 408);
  ctx.quadraticCurveTo(444, 388, 486, 405);
  ctx.quadraticCurveTo(444, 399, 398, 408);
  ctx.fill();

  ctx.beginPath();
  ctx.moveTo(626, 408);
  ctx.quadraticCurveTo(580, 388, 538, 405);
  ctx.quadraticCurveTo(580, 399, 626, 408);
  ctx.fill();
  ctx.globalAlpha = 1.0;

  // 5. Anatomical Nasal Bridge Highlight, Lateral Shadows & Nostrils
  const noseHi = ctx.createLinearGradient(512, 422, 512, 540);
  noseHi.addColorStop(0, 'rgba(255, 245, 238, 0.14)');
  noseHi.addColorStop(0.75, 'rgba(255, 245, 238, 0.20)');
  noseHi.addColorStop(1, 'rgba(255, 245, 238, 0)');
  ctx.fillStyle = noseHi;
  ctx.beginPath();
  ctx.ellipse(512, 485, 11, 56, 0, 0, Math.PI * 2);
  ctx.fill();

  // Soft lateral nasal shadows
  ctx.strokeStyle = 'rgba(15, 8, 6, 0.20)';
  ctx.lineWidth = 6;
  ctx.beginPath();
  ctx.moveTo(494, 434); ctx.quadraticCurveTo(488, 495, 482, 536);
  ctx.moveTo(530, 434); ctx.quadraticCurveTo(536, 495, 542, 536);
  ctx.stroke();

  // Subtly shaded nostrils beneath sculpted nasal alae
  ctx.fillStyle = 'rgba(14, 7, 5, 0.72)';
  ctx.beginPath();
  ctx.ellipse(494, 548, 10, 5.5, -0.22, 0, Math.PI * 2);
  ctx.ellipse(530, 548, 10, 5.5, 0.22, 0, Math.PI * 2);
  ctx.fill();

  // Philtrum dip
  ctx.fillStyle = 'rgba(15, 8, 6, 0.16)';
  ctx.beginPath();
  ctx.ellipse(512, 578, 8, 16, 0, 0, Math.PI * 2);
  ctx.fill();

  // 6. Natural Feathered Vermilion Lips & Perioral Cyanosis
  const lipAlpha = Math.min(1.0, Math.max(0.0, cyanosis));
  const currentLipColor = lipAlpha > 0.3 ? p.lipCyanotic : p.lipColor;
  ctx.fillStyle = currentLipColor;

  if (!mouthOpen) {
    // Upper lip (Cupid's bow)
    ctx.beginPath();
    ctx.moveTo(458, 616);
    ctx.quadraticCurveTo(486, 599, 512, 606);
    ctx.quadraticCurveTo(538, 599, 566, 616);
    ctx.quadraticCurveTo(512, 623, 458, 616);
    ctx.fill();

    // Lower lip (fuller center with gentle specular highlight)
    ctx.beginPath();
    ctx.moveTo(462, 618);
    ctx.quadraticCurveTo(512, 648, 562, 618);
    ctx.quadraticCurveTo(512, 625, 462, 618);
    ctx.fill();

    // Subtle lip parting line
    ctx.strokeStyle = 'rgba(18, 7, 6, 0.45)';
    ctx.lineWidth = 2.5;
    ctx.beginPath();
    ctx.moveTo(460, 617);
    ctx.quadraticCurveTo(512, 623, 564, 617);
    ctx.stroke();
  } else {
    // Open oral cavity for speech / pharyngeal exam ("Say Ah")
    ctx.fillStyle = '#2a090c';
    ctx.beginPath();
    ctx.ellipse(512, 626, 48, 24, 0, 0, Math.PI * 2);
    ctx.fill();

    ctx.fillStyle = '#be123c';
    ctx.beginPath();
    ctx.ellipse(512, 639, 34, 12, 0, 0, Math.PI * 2);
    ctx.fill();

    ctx.fillStyle = '#f1f5f9';
    ctx.fillRect(482, 608, 60, 6);
  }

  // Soft nasolabial folds & chin contour shadow
  ctx.strokeStyle = 'rgba(16, 9, 7, 0.14)';
  ctx.lineWidth = 3.5;
  ctx.beginPath();
  ctx.moveTo(476, 544); ctx.quadraticCurveTo(456, 590, 448, 632);
  ctx.moveTo(548, 544); ctx.quadraticCurveTo(568, 590, 576, 632);
  ctx.stroke();

  // Subtle stubble shadow for adult male phenotypes (adds realistic human facial depth)
  if (p.sex === 'male') {
    const beardGrad = ctx.createRadialGradient(512, 678, 25, 512, 665, 138);
    beardGrad.addColorStop(0, 'rgba(12, 9, 8, 0.22)');
    beardGrad.addColorStop(0.7, 'rgba(12, 9, 8, 0.10)');
    beardGrad.addColorStop(1, 'rgba(12, 9, 8, 0)');
    ctx.fillStyle = beardGrad;
    ctx.fillRect(365, 565, 294, 220);
  }

  // Keep reference to unused eyesClosed / pupilRadius parameters for backward-compatible signature
  void eyesClosed;
  void pupilRadius;

  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.generateMipmaps = true;
  tex.anisotropy = 4;
  return { canvas, tex, ctx };
}

// Fine Skin Micro-Relief Bump Map for Physically-Based Epidermal Realism (cached singleton)
let _cachedSkinBumpTex = null;
export function createSkinBumpTexture() {
  if (_cachedSkinBumpTex) return _cachedSkinBumpTex;
  const canvas = createCanvasElement(256, 256);
  const ctx = canvas.getContext('2d');
  ctx.fillStyle = '#808080';
  ctx.fillRect(0, 0, 256, 256);
  for (let i = 0; i < 3200; i++) {
    const x = (i * 89) % 256;
    const y = (i * 157) % 256;
    const tone = i % 2 === 0 ? '#707070' : '#909090';
    ctx.fillStyle = tone;
    ctx.fillRect(x, y, 2, 2);
  }
  const tex = new THREE.CanvasTexture(canvas);
  tex.wrapS = THREE.RepeatWrapping;
  tex.wrapT = THREE.RepeatWrapping;
  tex.repeat.set(6, 6);
  _cachedSkinBumpTex = tex;
  return tex;
}

// ----------------------------------------------------------------------------

// Sculpted 3D Human Cephalometric Head Geometry (cached singleton)
// IMPORTANT: phiStart = -Math.PI / 2 places UV center (u = 0.5) directly along +Z
// so BOTH the sculpted facial anatomy and UV texture face forward (+Z) with ZERO 90-degree misalignment!
let _cachedAnatomicalHeadGeo = null;
export function createAnatomicalHeadGeometry() {
  if (_cachedAnatomicalHeadGeo) return _cachedAnatomicalHeadGeo;
  const geo = new THREE.SphereGeometry(0.118, 44, 34, -Math.PI / 2, Math.PI * 2);
  const pos = geo.attributes.position;
  const v = new THREE.Vector3();

  for (let i = 0; i < pos.count; i++) {
    v.fromBufferAttribute(pos, i);

    // Realistic adult cranial silhouette: slightly narrower temples, tapered lower jaw/chin, fuller occiput
    const yNorm = v.y / 0.118; // -1 (chin) .. +1 (crown)
    v.x *= 0.84;
    v.y *= 1.08;
    v.z *= 0.96;

    // Taper mandible / lower face realistically toward the chin
    if (yNorm < -0.1) {
      const jawTaper = Math.min(1, (-yNorm - 0.1) / 0.9);
      v.x *= 1 - jawTaper * 0.28;
      if (v.z > 0) {
        v.z *= 1 - jawTaper * 0.10;
      } else {
        // Tuck submental/occipital nape smoothly into the neck
        v.z *= 1 - jawTaper * 0.32;
      }
    }

    // Anterior facial landmarks (+Z hemisphere)
    if (v.z > 0) {
      const y = v.y;
      const x = v.x;
      const absX = Math.abs(x);

      // 1. Supraorbital Brow Ridge
      if (y > 0.026 && y < 0.052 && absX < 0.062) {
        const browWave = Math.sin(((y - 0.026) / 0.026) * Math.PI) * Math.cos((absX / 0.062) * (Math.PI / 2));
        v.z += browWave * 0.0075;
      }

      // 2. Inset Orbital Cavities (Recessed Eye Sockets holding the 3D eyeballs)
      if (y > -0.002 && y < 0.036 && absX > 0.014 && absX < 0.056) {
        const socketDepth = Math.sin(((y + 0.002) / 0.038) * Math.PI) * Math.sin(((absX - 0.014) / 0.042) * Math.PI);
        v.z -= socketDepth * 0.015;
      }

      // 3. Sculpted Nasal Bridge, Dorsum, Tip & Alae (anatomical proportion — never a giant cone)
      if (y > -0.026 && y < 0.032 && absX < 0.021) {
        const wFactor = Math.cos((absX / 0.021) * (Math.PI / 2));
        const yFactor = y > -0.012 ? (0.032 - y) / 0.044 : Math.max(0, 1 - (-0.012 - y) / 0.014);
        const noseProj = Math.max(0, yFactor) * wFactor * 0.021;
        v.z += noseProj;
      }

      // 4. Zygomatic Cheekbone Arch
      if (y > -0.026 && y < 0.016 && absX > 0.034 && absX < 0.080) {
        const cheek = Math.sin(((y + 0.026) / 0.042) * Math.PI) * Math.sin(((absX - 0.034) / 0.046) * Math.PI);
        v.z += cheek * 0.010;
        v.x += Math.sign(x) * cheek * 0.004;
      }

      // 5. Subtle Hollow Beneath Cheekbones (Buccal contour)
      if (y > -0.060 && y < -0.024 && absX > 0.036 && absX < 0.072) {
        const buccal = Math.sin(((y + 0.060) / 0.036) * Math.PI) * Math.sin(((absX - 0.036) / 0.036) * Math.PI);
        v.z -= buccal * 0.0045;
      }

      // 6. Upper & Lower Lips (Vermilion shelf & philtrum)
      if (y > -0.062 && y < -0.030 && absX < 0.034) {
        const lipW = Math.cos((absX / 0.034) * (Math.PI / 2));
        const lipH = Math.sin(((y + 0.062) / 0.032) * Math.PI);
        v.z += lipW * lipH * 0.011;
        if (y > -0.044 && absX < 0.006) {
          v.z -= 0.0025; // Philtrum groove
        }
      }

      // 7. Labiomental Fold & Sculpted Anatomical Chin
      if (y > -0.104 && y < -0.066 && absX < 0.034) {
        const chin = Math.sin(((y + 0.104) / 0.038) * Math.PI) * Math.cos((absX / 0.034) * (Math.PI / 2));
        v.z += chin * 0.013;
      }
    }

    pos.setXYZ(i, v.x, v.y, v.z);
  }

  geo.computeVertexNormals();
  _cachedAnatomicalHeadGeo = geo;
  return geo;
}

// Sculpted 3D Anatomical Ear
export function createSculptedEar(isRight, earM) {
  const earG = new THREE.Group();
  const helix = new THREE.Mesh(
    new THREE.TorusGeometry(0.020, 0.0045, 10, 20, Math.PI * 1.35),
    earM
  );
  helix.rotation.z = isRight ? 0.18 : -0.18;
  helix.rotation.y = isRight ? -0.3 : 0.3;
  earG.add(helix);

  const concha = new THREE.Mesh(
    new THREE.SphereGeometry(0.012, 12, 10, 0, Math.PI),
    earM
  );
  concha.rotation.y = Math.PI / 2;
  concha.scale.set(0.55, 1.15, 0.38);
  concha.position.set(isRight ? -0.003 : 0.003, 0, 0.001);
  earG.add(concha);

  const lobule = new THREE.Mesh(
    new THREE.SphereGeometry(0.0075, 10, 10),
    earM
  );
  lobule.scale.set(0.75, 1.25, 0.55);
  lobule.position.set(isRight ? -0.002 : 0.002, -0.020, 0);
  earG.add(lobule);

  return earG;
}

// True 3D Eyeball with Detailed Iris, Pupil, Specular Catchlight & Natural Hooded Eyelids
export const NATURAL_UPPER_LID_ANGLE = -0.62;

export function createDetailed3DEye(isRight, p, _skinMat) {
  const eyeG = new THREE.Group();

  const scleraM = new THREE.MeshStandardMaterial({
    color: 0xeee9e2,
    roughness: 0.22,
    metalness: 0.02,
  });
  const sclera = new THREE.Mesh(new THREE.SphereGeometry(0.0112, 18, 14), scleraM);
  eyeG.add(sclera);

  // Outer limbal ring + realistic iris disc
  const limbalM = new THREE.MeshBasicMaterial({ color: 0x161210 });
  const limbal = new THREE.Mesh(new THREE.CircleGeometry(0.0064, 22), limbalM);
  limbal.position.set(0, 0, 0.0110);
  eyeG.add(limbal);

  const irisM = new THREE.MeshStandardMaterial({
    color: new THREE.Color(p.eyeColor),
    roughness: 0.18,
    metalness: 0.06,
  });
  const iris = new THREE.Mesh(new THREE.CircleGeometry(0.0058, 22), irisM);
  iris.position.set(0, 0, 0.0112);
  eyeG.add(iris);

  const pupilM = new THREE.MeshBasicMaterial({ color: 0x050507 });
  const pupil = new THREE.Mesh(new THREE.CircleGeometry(0.0030, 18), pupilM);
  pupil.position.set(0, 0, 0.0114);
  eyeG.add(pupil);

  // Subtle moist corneal catchlight (brings eyes to life without heavy clearcoat shader)
  const glintM = new THREE.MeshBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.78 });
  const glint = new THREE.Mesh(new THREE.CircleGeometry(0.0012, 10), glintM);
  glint.position.set(0.0020, 0.0022, 0.0116);
  eyeG.add(glint);

  // Natural hooded upper & lower eyelids (rest gently over top 25% of iris for calm human gaze)
  const eyelidM = new THREE.MeshStandardMaterial({
    color: new THREE.Color(p.skinBase),
    roughness: 0.62,
    metalness: 0.02,
  });
  const upperLid = new THREE.Mesh(
    new THREE.SphereGeometry(0.0124, 18, 12, 0, Math.PI * 2, 0, Math.PI * 0.56),
    eyelidM
  );
  upperLid.rotation.x = NATURAL_UPPER_LID_ANGLE;
  eyeG.add(upperLid);

  const lowerLid = new THREE.Mesh(
    new THREE.SphereGeometry(0.0122, 16, 10, 0, Math.PI * 2, Math.PI * 0.60, Math.PI * 0.40),
    eyelidM
  );
  lowerLid.rotation.x = 0.34;
  eyeG.add(lowerLid);

  // Delicate dark lash line along upper eyelid margin
  const lashM = new THREE.MeshStandardMaterial({ color: new THREE.Color(p.browColor || '#0e0b09'), roughness: 0.92 });
  const lashArc = new THREE.Mesh(new THREE.TorusGeometry(0.0123, 0.0010, 6, 16, Math.PI * 0.72), lashM);
  lashArc.rotation.z = Math.PI * 0.14;
  lashArc.position.set(0, 0.002, 0.0035);
  upperLid.add(lashArc);

  void isRight;
  return { eyeG, iris, pupil, upperLid, lowerLid, sclera, eyelidM };
}

// Precordial 6-Lead ECG Electrodes & Lead Wires on Chest
function createChestEcgLeads(torsoGroup) {
  const ecgG = new THREE.Group();
  const padM = new THREE.MeshStandardMaterial({ color: 0xf8fafc, roughness: 0.4, metalness: 0.1 });
  const studM = new THREE.MeshStandardMaterial({ color: 0xd4d4d8, roughness: 0.1, metalness: 0.95 });

  const precordial = [
    { label: 'V1', col: 0xdc2626, x: 0.04, y: 0.14, z: 0.12 },
    { label: 'V2', col: 0xeab308, x: -0.04, y: 0.14, z: 0.12 },
    { label: 'V3', col: 0x16a34a, x: -0.09, y: 0.08, z: 0.14 },
    { label: 'V4', col: 0x2563eb, x: -0.13, y: 0.02, z: 0.15 },
    { label: 'V5', col: 0xf97316, x: -0.17, y: 0.01, z: 0.12 },
    { label: 'V6', col: 0x7c3aed, x: -0.19, y: 0.01, z: 0.07 },
  ];

  precordial.forEach(({ col, x, y, z }) => {
    const pad = new THREE.Mesh(new THREE.CylinderGeometry(0.014, 0.014, 0.003, 16), padM);
    pad.position.set(x, y, z);
    pad.rotation.x = Math.PI / 2;
    ecgG.add(pad);

    const stud = new THREE.Mesh(new THREE.CylinderGeometry(0.004, 0.004, 0.006, 12), studM);
    stud.position.set(x, y, z + 0.003);
    stud.rotation.x = Math.PI / 2;
    ecgG.add(stud);

    const wireMat = new THREE.MeshStandardMaterial({ color: col, roughness: 0.5, metalness: 0.2 });
    const clamp = new THREE.Mesh(new THREE.BoxGeometry(0.009, 0.009, 0.008), wireMat);
    clamp.position.set(x, y, z + 0.006);
    ecgG.add(clamp);
  });

  torsoGroup.add(ecgG);
}

// BUILD ANATOMICALLY CONTOURED PATIENT MESH
// ----------------------------------------------------------------------------
export function buildRealisticPatient(interactables, initialPhenotype = 'black-male') {
  const g = new THREE.Group();
  let currentPhenotypeKey = initialPhenotype;
  let currentCyanosis = 0.0;
  let currentDiaphoresis = 0.0;
  let mouthOpen = false;
  let sootLevel = 0.0;
  let woundLevel = 0.0;

  let headTexData = createPatientHeadTexture(currentPhenotypeKey, {
    cyanosis: 0,
    diaphoresis: 0,
    mouthOpen: false,
  });

  // Natural PBR Skin Materials (MeshStandardMaterial with epidermal bump relief — compiles 10x faster on all GPUs)
  const skinBumpTex = createSkinBumpTexture();
  const skinMat = new THREE.MeshStandardMaterial({
    map: headTexData.tex,
    bumpMap: skinBumpTex,
    bumpScale: 0.0014,
    roughness: 0.56,
    metalness: 0.02,
  });

  const bodySkinColor = new THREE.Color(PATIENT_PHENOTYPES[currentPhenotypeKey].skinBase);
  const bodySkinMat = new THREE.MeshStandardMaterial({
    color: bodySkinColor,
    bumpMap: skinBumpTex,
    bumpScale: 0.0012,
    roughness: 0.60,
    metalness: 0.02,
  });

  const gownTex = createHospitalGownTexture();
  const gownMat = new THREE.MeshStandardMaterial({
    map: gownTex,
    roughness: 0.88,
    metalness: 0.02,
  });

  const beddingTex = createHospitalBeddingTexture();
  const beddingMat = new THREE.MeshStandardMaterial({
    map: beddingTex,
    roughness: 0.90,
    metalness: 0.01,
  });

  // Container for procedural body meshes (hidden automatically when a rigged GLB human loads)
  const proceduralBodyRoot = new THREE.Group();
  proceduralBodyRoot.name = 'procedural_patient_body';
  g.add(proceduralBodyRoot);

  // 1. SLEEK CONTOURED HOSPITAL PILLOW (Cradles the occiput cleanly behind the head)
  const pillowGroup = new THREE.Group();
  pillowGroup.position.set(0, 0.78, -0.155);
  pillowGroup.rotation.x = -0.52;

  const pillowMesh = new THREE.Mesh(
    new THREE.SphereGeometry(0.30, 22, 14),
    beddingMat
  );
  pillowMesh.scale.set(0.92, 0.18, 0.48);
  pillowMesh.castShadow = true;
  pillowMesh.receiveShadow = true;
  pillowGroup.add(pillowMesh);
  g.add(pillowGroup);

  // 2. CONTOURED TORSO & CHEST CAGE
  const torsoGroup = new THREE.Group();
  torsoGroup.position.set(0, 0.44, 0.24);
  torsoGroup.rotation.x = -0.55;

  const torsoMesh = new THREE.Mesh(
    new THREE.CylinderGeometry(0.21, 0.19, 0.52, 28),
    gownMat
  );
  torsoMesh.scale.set(1.14, 1.0, 0.72);
  torsoMesh.castShadow = true;
  torsoMesh.receiveShadow = true;
  torsoGroup.add(torsoMesh);
  torsoMesh.userData = { action: 'inspect:respiratory_effort', label: 'Assess Work of Breathing / Chest Wall Expansion' };
  interactables.push(torsoMesh);

  // Smooth rounded shoulder yoke & deltoid caps nestled seamlessly into torso
  const shoulderYoke = new THREE.Mesh(new THREE.SphereGeometry(0.20, 22, 16), gownMat);
  shoulderYoke.scale.set(1.26, 0.44, 0.72);
  shoulderYoke.position.set(0, 0.23, -0.005);
  shoulderYoke.castShadow = true;
  torsoGroup.add(shoulderYoke);

  [-0.225, 0.225].forEach((sx) => {
    const deltoid = new THREE.Mesh(new THREE.SphereGeometry(0.072, 16, 14), gownMat);
    deltoid.scale.set(0.95, 0.88, 0.92);
    deltoid.position.set(sx, 0.19, 0.0);
    deltoid.castShadow = true;
    torsoGroup.add(deltoid);
  });

  // Flush Upper Sternal Notch & Clavicle Collar (tucked smoothly inside gown neckline)
  const sternalSkin = new THREE.Mesh(
    new THREE.SphereGeometry(0.095, 18, 12),
    bodySkinMat
  );
  sternalSkin.scale.set(1.18, 0.42, 0.62);
  sternalSkin.position.set(0, 0.26, 0.025);
  torsoGroup.add(sternalSkin);

  // Subtle Curved Clavicles (Left & Right) seated flush on upper chest
  const clavicleL = new THREE.Mesh(new THREE.CylinderGeometry(0.009, 0.008, 0.13, 10), bodySkinMat);
  clavicleL.rotation.z = Math.PI / 2.25;
  clavicleL.position.set(-0.072, 0.268, 0.068);
  const clavicleR = new THREE.Mesh(new THREE.CylinderGeometry(0.009, 0.008, 0.13, 10), bodySkinMat);
  clavicleR.rotation.z = -Math.PI / 2.25;
  clavicleR.position.set(0.072, 0.268, 0.068);
  torsoGroup.add(clavicleL, clavicleR);

  // 3. ANATOMICAL NECK & JVP VEIN (Sized realistically to meet the cranial base)
  const neckGroup = new THREE.Group();
  neckGroup.position.set(0, 0.31, 0.01);
  const neckMesh = new THREE.Mesh(new THREE.CylinderGeometry(0.056, 0.068, 0.14, 24), bodySkinMat);
  neckMesh.castShadow = true;
  neckGroup.add(neckMesh);

  // Subtle Thyroid Cartilage Contour
  const adamsApple = new THREE.Mesh(new THREE.SphereGeometry(0.012, 12, 10), bodySkinMat);
  adamsApple.scale.set(0.9, 1.1, 0.7);
  adamsApple.position.set(0, 0.01, 0.056);
  neckGroup.add(adamsApple);

  // Right Internal Jugular Vein (JVP)
  const jvpMat = new THREE.MeshBasicMaterial({ color: 0x38bdf8, transparent: true, opacity: 0.45 });
  const jvpVein = new THREE.Mesh(new THREE.CylinderGeometry(0.0055, 0.0055, 0.075, 8), jvpMat);
  jvpVein.position.set(0.048, 0.005, 0.036);
  jvpVein.rotation.z = -0.22;
  jvpVein.userData = { action: 'inspect:jvp', label: 'Inspect Jugular Venous Pressure (JVP at 45°)' };
  interactables.push(jvpVein);
  neckGroup.add(jvpVein);

  torsoGroup.add(neckGroup);

  // 4. PRECISE CLINICAL AUSCULTATION & TACTILE PALPATION LANDMARKS
  const auscRingMat = new THREE.MeshBasicMaterial({ color: 0x00f0ff, transparent: true, opacity: 0.75 });
  const auscCoreMat = new THREE.MeshBasicMaterial({ color: 0x0284c7, transparent: true, opacity: 0.35 });

  const makeAuscNode = (action, label, x, y, z) => {
    const nodeGroup = new THREE.Group();
    nodeGroup.position.set(x, y, z);
    nodeGroup.rotation.x = -0.55;

    // Outer glowing cyan clinical target ring
    const ring = new THREE.Mesh(new THREE.RingGeometry(0.024, 0.034, 24), auscRingMat);
    nodeGroup.add(ring);

    // Inner semitransparent target disc
    const core = new THREE.Mesh(new THREE.CircleGeometry(0.022, 16), auscCoreMat);
    core.position.z = 0.001;
    nodeGroup.add(core);

    nodeGroup.userData = { action, label };
    ring.userData = { action, label };
    core.userData = { action, label };

    interactables.push(ring, core);
    g.add(nodeGroup);
    return nodeGroup;
  };

  // Cardiac Auscultation Landmarks (4 Primary Valve Areas + Erb's Point)
  makeAuscNode('auscultate:aortic', 'Aortic Area (2nd Right Intercostal Space, Sternal Edge)', 0.06, 0.60, 0.22);
  makeAuscNode('auscultate:pulmonic', 'Pulmonic Area (2nd Left Intercostal Space, Sternal Edge)', -0.06, 0.60, 0.22);
  makeAuscNode('auscultate:erbs', "Erb's Point (3rd Left Intercostal Space, Sternal Edge)", -0.05, 0.52, 0.28);
  makeAuscNode('auscultate:tricuspid', 'Tricuspid Area (4th/5th Left Lower Sternal Border)', -0.04, 0.44, 0.34);
  makeAuscNode('auscultate:mitral', 'Mitral Apex (5th Left Intercostal Space, Mid-Clavicular Line)', -0.14, 0.40, 0.38);

  // Anterior Pulmonary Auscultation Landmarks
  makeAuscNode('auscultate:right_upper', 'Right Upper Lobe (1st/2nd ICS Anterior Chest)', 0.12, 0.56, 0.25);
  makeAuscNode('auscultate:left_upper', 'Left Upper Lobe (1st/2nd ICS Anterior Chest)', -0.12, 0.56, 0.25);
  makeAuscNode('auscultate:right_middle', 'Right Middle Lobe (4th ICS Anterior Right MCL)', 0.13, 0.46, 0.32);
  makeAuscNode('auscultate:right_lower', 'Right Lower Lobe Base (Coarse Inspiratory Crackles in Pneumonia)', 0.14, 0.36, 0.40);
  makeAuscNode('auscultate:left_lower', 'Left Lower Lobe Base (Normal Vesicular Breath Sounds)', -0.14, 0.36, 0.40);

  // Posterior Pulmonary Auscultation Landmarks (Accessible when patient sits forward)
  const postNodes = [
    makeAuscNode('auscultate:post_right_base', 'Posterior Right Lung Base (Marked Inspiratory Crackles & Crepitations)', 0.14, 0.50, -0.10),
    makeAuscNode('auscultate:post_left_base', 'Posterior Left Lung Base (Vesicular Breath Sounds)', -0.14, 0.50, -0.10),
    makeAuscNode('auscultate:post_interscapular', 'Interscapular Region (Bronchial Breathing)', 0.0, 0.62, -0.12),
  ];

  // Peripheral Tactile Palpation Points
  const pulseRingMat = new THREE.MeshBasicMaterial({ color: 0xef4444, transparent: true, opacity: 0.85 });
  const pulseCoreMat = new THREE.MeshBasicMaterial({ color: 0xb91c1c, transparent: true, opacity: 0.45 });
  const radialPulseAnimMesh = new THREE.Mesh(new THREE.RingGeometry(0.018, 0.026, 20), pulseRingMat);

  const makePulseNode = (action, label, x, y, z) => {
    const pGroup = new THREE.Group();
    pGroup.position.set(x, y, z);

    const ring = (action === 'palpate:radial') ? radialPulseAnimMesh : new THREE.Mesh(new THREE.RingGeometry(0.018, 0.026, 20), pulseRingMat);
    pGroup.add(ring);

    const core = new THREE.Mesh(new THREE.CircleGeometry(0.016, 16), pulseCoreMat);
    core.position.z = 0.001;
    pGroup.add(core);

    pGroup.userData = { action, label };
    ring.userData = { action, label };
    core.userData = { action, label };
    interactables.push(ring, core);
    g.add(pGroup);
    return pGroup;
  };

  makePulseNode('palpate:radial', 'Palpate Right Radial Artery Pulse (Wrist)', 0.32, 0.21, 0.82);
  makePulseNode('palpate:carotid', 'Palpate Right Carotid Artery Pulse (Anterior Triangle of Neck)', 0.08, 0.72, 0.08);
  makePulseNode('palpate:temperature', 'Assess Tactile Core Temperature & Diaphoresis (Forehead)', 0, 0.94, 0.05);
  makePulseNode('palpate:pupils', 'Pupillary Light Reflex & Symmetry (Penlight Beam)', 0, 0.88, 0.08);
  makePulseNode('palpate:trachea', 'Palpate Tracheal Position in Suprasternal Notch (Alignment)', 0, 0.68, 0.16);
  makePulseNode('palpate:edema', 'Assess Pre-Tibial & Ankle Pitting Edema (Shin / Malleolus)', -0.16, 0.14, 1.25);
  makePulseNode('palpate:abdomen', 'Abdominal 4-Quadrant Palpation (Epigastrium & Right Upper Quadrant)', 0, 0.28, 0.55);

  proceduralBodyRoot.add(torsoGroup);
  createChestEcgLeads(torsoGroup);

  // 5. CONTINUOUS COAXIAL SCULPTED HUMAN HEAD, 3D EYES, BROWS & ARTICULATED JAW
  // Anchored cleanly above the anatomical neck so the jawline and neck show naturally above the gown collar
  const headGroup = new THREE.Group();
  headGroup.position.set(0, 0.83, 0.032);
  headGroup.rotation.x = -0.04;

  // Anatomically Sculpted Cephalometric Facial Mesh (rotation.y = 0 -> coaxially aligned with +Z!)
  const headMesh = new THREE.Mesh(createAnatomicalHeadGeometry(), skinMat);
  headMesh.castShadow = true;
  headMesh.receiveShadow = true;
  headGroup.add(headMesh);
  headMesh.userData = { action: 'inspect:general', label: 'Inspect Patient Facial Features, Distress & Pallor' };
  interactables.push(headMesh);

  // 3D Spherical Eyeballs recessed cleanly inside the sculpted orbital sockets
  const eyeLeft = createDetailed3DEye(false, PATIENT_PHENOTYPES[currentPhenotypeKey], skinMat);
  eyeLeft.eyeG.position.set(-0.032, 0.017, 0.088);
  headGroup.add(eyeLeft.eyeG);

  const eyeRight = createDetailed3DEye(true, PATIENT_PHENOTYPES[currentPhenotypeKey], skinMat);
  eyeRight.eyeG.position.set(0.032, 0.017, 0.088);
  headGroup.add(eyeRight.eyeG);

  // Sculpted 3D Articulated Eyebrow Arches (respond to pain/anxiety furrow)
  const browMat = new THREE.MeshStandardMaterial({
    color: new THREE.Color(PATIENT_PHENOTYPES[currentPhenotypeKey].browColor),
    roughness: 0.92,
    metalness: 0.02,
  });
  const makeBrow = (side) => {
    const curve = new THREE.CatmullRomCurve3([
      new THREE.Vector3(side * 0.014, 0.037, 0.103),
      new THREE.Vector3(side * 0.034, 0.041, 0.100),
      new THREE.Vector3(side * 0.052, 0.035, 0.091),
    ]);
    return new THREE.Mesh(new THREE.TubeGeometry(curve, 10, 0.0034, 6, false), browMat);
  };
  const browLeft = makeBrow(-1);
  const browRight = makeBrow(1);
  headGroup.add(browLeft, browRight);

  // Sculpted 3D Anatomical Ears (Helix, Concha & Lobe) tucked cleanly on temporal sides
  const earL = createSculptedEar(false, bodySkinMat);
  earL.position.set(-0.099, 0.006, -0.006);
  const earR = createSculptedEar(true, bodySkinMat);
  earR.position.set(0.099, 0.006, -0.006);
  headGroup.add(earL, earR);

  // Integrated Articulated Lower-Jaw & Oral Aperture (replaces protruding chin sphere & red box)
  const jawGroup = new THREE.Group();
  jawGroup.position.set(0, -0.048, 0.088);
  const oralCavityMesh = new THREE.Mesh(
    new THREE.SphereGeometry(0.018, 16, 12),
    new THREE.MeshStandardMaterial({ color: 0x2b080b, roughness: 0.45 })
  );
  oralCavityMesh.scale.set(1.25, 0.35, 0.45);
  oralCavityMesh.position.set(0, 0.002, -0.002);
  oralCavityMesh.visible = false;
  jawGroup.add(oralCavityMesh);

  const lowerLipMesh = new THREE.Mesh(
    new THREE.SphereGeometry(0.017, 14, 10),
    new THREE.MeshStandardMaterial({
      color: new THREE.Color(PATIENT_PHENOTYPES[currentPhenotypeKey].lipColor),
      roughness: 0.44,
      metalness: 0.02,
    })
  );
  lowerLipMesh.scale.set(1.45, 0.34, 0.45);
  lowerLipMesh.position.set(0, -0.006, 0.004);
  jawGroup.add(lowerLipMesh);
  headGroup.add(jawGroup);

  // Demographic Contoured Hair Styling (fits naturally to the sculpted cranium)
  const hairMat = new THREE.MeshStandardMaterial({
    color: new THREE.Color(PATIENT_PHENOTYPES[currentPhenotypeKey].hairColor),
    roughness: 0.94,
    metalness: 0.04,
  });

  const hairGroup = new THREE.Group();
  const hairCrown = new THREE.Mesh(
    new THREE.SphereGeometry(0.119, 28, 20, 0, Math.PI * 2, 0, Math.PI * 0.56),
    hairMat
  );
  hairCrown.scale.set(0.86, 1.06, 0.98);
  hairCrown.position.set(0, 0.014, -0.008);
  hairCrown.rotation.x = -0.22;
  hairCrown.castShadow = true;
  hairGroup.add(hairCrown);

  const hairBackBun = new THREE.Mesh(new THREE.SphereGeometry(0.052, 16, 14), hairMat);
  hairBackBun.position.set(0, 0.03, -0.105);
  hairBackBun.visible = PATIENT_PHENOTYPES[currentPhenotypeKey].sex === 'female';
  hairGroup.add(hairBackBun);
  headGroup.add(hairGroup);

  // High-Flow Oxygen Mask (hidden until applied)
  const o2MaskMesh = new THREE.Mesh(
    new THREE.ConeGeometry(0.056, 0.082, 18),
    new THREE.MeshStandardMaterial({ color: 0x86efac, transparent: true, opacity: 0.48, roughness: 0.18 })
  );
  o2MaskMesh.rotation.x = Math.PI / 2.1;
  o2MaskMesh.position.set(0, -0.025, 0.118);
  o2MaskMesh.visible = false;
  headGroup.add(o2MaskMesh);

  proceduralBodyRoot.add(headGroup);

  // 6. CONTINUOUS ANATOMICAL ARMS (Watertight Shoulder -> Gown Sleeve -> Elbow -> Forearm -> Wrist -> Hand)
  const upAxis = new THREE.Vector3(0, 1, 0);
  function addLimbSegment(startVec, endVec, radiusTop, radiusBot, material) {
    const dir = new THREE.Vector3().subVectors(endVec, startVec);
    const len = dir.length();
    const mesh = new THREE.Mesh(new THREE.CylinderGeometry(radiusTop, radiusBot, len, 16), material);
    mesh.position.addVectors(startVec, endVec).multiplyScalar(0.5);
    mesh.quaternion.setFromUnitVectors(upAxis, dir.normalize());
    mesh.castShadow = true;
    mesh.receiveShadow = true;
    proceduralBodyRoot.add(mesh);
    return mesh;
  }

  [-1, 1].forEach((side) => {
    // Exact world-in-patient-group shoulder point matching torso deltoid cap
    const shoulderPt = new THREE.Vector3(side * 0.225, 0.585, 0.145);
    const elbowPt = new THREE.Vector3(side * 0.265, 0.275, 0.39);
    const wristPt = new THREE.Vector3(side * 0.275, 0.19, 0.805);

    // Upper arm in hospital gown sleeve (shoulder -> elbow)
    addLimbSegment(shoulderPt, elbowPt, 0.058, 0.048, gownMat);

    // Smooth elbow joint contour transitioning into bare forearm
    const elbowJoint = new THREE.Mesh(new THREE.SphereGeometry(0.043, 14, 12), bodySkinMat);
    elbowJoint.position.copy(elbowPt);
    elbowJoint.castShadow = true;
    proceduralBodyRoot.add(elbowJoint);

    // Bare anatomical forearm resting along bed sheet (elbow -> wrist)
    addLimbSegment(elbowPt, wristPt, 0.043, 0.033, bodySkinMat);
  });

  // Detailed Hands with 5 Individual Fingers
  function createDetailedHand(isRight = true) {
    const handG = new THREE.Group();
    const palm = new THREE.Mesh(new THREE.SphereGeometry(0.040, 14, 12), bodySkinMat);
    palm.scale.set(0.92, 0.36, 1.02);
    palm.castShadow = true;
    handG.add(palm);

    const fingerGeo = new THREE.CapsuleGeometry(0.0065, 0.030, 6, 8);
    const fingerPositions = [
      [-0.036, 0.001, 0.016, Math.PI / 4],
      [-0.024, 0.001, 0.048, 0],
      [-0.008, 0.001, 0.053, 0],
      [0.008, 0.001, 0.050, 0],
      [0.024, 0.001, 0.043, 0],
    ];

    fingerPositions.forEach(([fx, fy, fz, rz]) => {
      const fMesh = new THREE.Mesh(fingerGeo, bodySkinMat);
      fMesh.rotation.x = Math.PI / 2;
      fMesh.rotation.z = isRight ? rz : -rz;
      fMesh.position.set(isRight ? fx : -fx, fy, fz);
      handG.add(fMesh);
    });

    return handG;
  }

  const handLeftGroup = createDetailedHand(false);
  handLeftGroup.position.set(-0.29, 0.18, 0.85);
  const handRightGroup = createDetailedHand(true);
  handRightGroup.position.set(0.29, 0.18, 0.85);
  handRightGroup.userData = { action: 'inspect:hands', label: 'Inspect Hands, Periphery, Clubbing & Nails' };
  interactables.push(handRightGroup);
  proceduralBodyRoot.add(handLeftGroup, handRightGroup);

  // Capillary Refill Testing Nail Bed (Right Index)
  const nailMat = new THREE.MeshStandardMaterial({ color: 0xfbcfe8, roughness: 0.3 });
  const nailMesh = new THREE.Mesh(new THREE.BoxGeometry(0.012, 0.004, 0.016), nailMat);
  nailMesh.position.set(0.285, 0.198, 0.91);
  nailMesh.userData = { action: 'test:crt', label: 'Test Capillary Refill Time (Nail Bed Blanching)' };
  interactables.push(nailMesh);
  g.add(nailMesh);

  // Barcoded Hospital ID Wristband (Left Wrist)
  const wristBandTex = createCanvasElement(256, 64);
  const wCtx = wristBandTex.getContext('2d');
  wCtx.fillStyle = '#ffffff'; wCtx.fillRect(0, 0, 256, 64);
  wCtx.fillStyle = '#ef4444'; wCtx.fillRect(0, 0, 32, 64);
  wCtx.fillStyle = '#0f172a';
  wCtx.font = 'bold 12px monospace';
  wCtx.fillText('SMITH, JOHN 14-04-1978', 38, 22);
  wCtx.fillText('NHS# 492 819 0281 | ALLERGY: PEN', 38, 44);
  const bandCanvasTex = new THREE.CanvasTexture(wristBandTex);
  const wristBand = new THREE.Mesh(
    new THREE.CylinderGeometry(0.046, 0.046, 0.035, 16),
    new THREE.MeshStandardMaterial({ map: bandCanvasTex, roughness: 0.4 })
  );
  wristBand.rotation.x = Math.PI / 2;
  wristBand.position.set(-0.31, 0.19, 0.82);
  wristBand.userData = { action: 'inspect:wristband', label: 'Check Hospital ID Wristband & Patient Identifiers' };
  interactables.push(wristBand);
  g.add(wristBand);

  // 20G IV Cannula on Right Hand Dorsum with Sterile Tegaderm
  const cannulaGroup = new THREE.Group();
  cannulaGroup.position.set(0.31, 0.20, 0.84);
  const tegaderm = new THREE.Mesh(
    new THREE.PlaneGeometry(0.05, 0.04),
    new THREE.MeshStandardMaterial({ color: 0xffffff, transparent: true, opacity: 0.45, roughness: 0.1 })
  );
  tegaderm.rotation.x = -Math.PI / 2;
  cannulaGroup.add(tegaderm);

  const hub = new THREE.Mesh(new THREE.BoxGeometry(0.012, 0.012, 0.024), new THREE.MeshStandardMaterial({ color: 0xec4899, roughness: 0.3 }));
  hub.position.set(0, 0.008, 0);
  cannulaGroup.add(hub);
  cannulaGroup.userData = { action: 'inspect:iv', label: 'Inspect 20G IV Cannula Access Site & Patency' };
  interactables.push(cannulaGroup);
  g.add(cannulaGroup);

  // Pulse Oximeter Clip on Right Index Finger
  const oxClip = new THREE.Mesh(new THREE.BoxGeometry(0.032, 0.022, 0.048), new THREE.MeshStandardMaterial({ color: 0x0288d1, roughness: 0.3 }));
  oxClip.position.set(0.285, 0.205, 0.90);
  oxClip.visible = false;
  g.add(oxClip);

  // 7. DRAPED HOSPITAL BED LINENS
  const beddingGroup = new THREE.Group();
  beddingGroup.position.set(0, 0.12, 0.72);

  const sheetDrape = new THREE.Mesh(
    new THREE.BoxGeometry(0.88, 0.18, 0.94),
    beddingMat
  );
  sheetDrape.castShadow = true;
  sheetDrape.receiveShadow = true;
  beddingGroup.add(sheetDrape);

  const sheetCuff = new THREE.Mesh(
    new THREE.BoxGeometry(0.90, 0.03, 0.14),
    new THREE.MeshStandardMaterial({ color: 0xf8fafc, roughness: 0.85 })
  );
  sheetCuff.position.set(0, 0.10, -0.40);
  beddingGroup.add(sheetCuff);
  g.add(beddingGroup);

  // 8. PHOTOREALISTIC PATHOLOGY SUBSYSTEM (Burns, Trauma, Emesis, Sepsis)

  // 8A. THERMAL FLAME BURN SYSTEM (Partial & Full-Thickness with 3D Blisters)
  const burnGroup = new THREE.Group();
  burnGroup.position.set(-0.31, 0.21, 0.65);

  const burnTex = createCanvasElement(512, 512);
  const bCtx = burnTex.getContext('2d');
  // Raw denuded dermis
  bCtx.fillStyle = '#b91c1c'; bCtx.fillRect(0, 0, 512, 512);
  // Charred necrotic coagulated tissue
  bCtx.fillStyle = '#1c1917';
  for (let i = 0; i < 70; i++) {
    bCtx.beginPath();
    bCtx.arc(Math.random() * 512, Math.random() * 512, 12 + Math.random() * 26, 0, Math.PI * 2);
    bCtx.fill();
  }
  // Serous exudate sheen
  bCtx.fillStyle = 'rgba(254, 240, 138, 0.82)';
  for (let i = 0; i < 45; i++) {
    bCtx.beginPath();
    bCtx.arc(Math.random() * 512, Math.random() * 512, 8 + Math.random() * 16, 0, Math.PI * 2);
    bCtx.fill();
  }
  const burnCanvasTex = new THREE.CanvasTexture(burnTex);
  const burnSleeve = new THREE.Mesh(
    new THREE.CylinderGeometry(0.046, 0.042, 0.28, 24),
    new THREE.MeshStandardMaterial({ map: burnCanvasTex, roughness: 0.32, metalness: 0.08 })
  );
  burnSleeve.rotation.x = Math.PI / 2;
  burnGroup.add(burnSleeve);

  // 3D Translucent Fluid-Filled Tense Blister Vesicles
  const blisterMat = new THREE.MeshStandardMaterial({
    color: 0xfef08a,
    transparent: true,
    opacity: 0.82,
    roughness: 0.12,
    metalness: 0.05,
  });
  const blisterLocs = [
    [0.038, 0.02, 0.04, 0.016],
    [-0.035, 0.015, -0.06, 0.019],
    [0.02, 0.032, -0.02, 0.014],
    [-0.01, 0.035, 0.08, 0.022],
    [0.032, -0.01, -0.08, 0.015],
  ];
  blisterLocs.forEach(([bx, by, bz, br]) => {
    const blister = new THREE.Mesh(new THREE.SphereGeometry(br, 12, 12), blisterMat);
    blister.scale.set(1.2, 0.6, 1.2);
    blister.position.set(bx, by, bz);
    burnGroup.add(blister);
  });

  // Anterior Upper Chest Flame Burn Patch
  const chestBurn = new THREE.Mesh(
    new THREE.CircleGeometry(0.085, 20),
    new THREE.MeshStandardMaterial({ map: burnCanvasTex, roughness: 0.35 })
  );
  chestBurn.position.set(0.10, 0.44, 0.32);
  chestBurn.rotation.x = -0.55;
  burnGroup.add(chestBurn);

  burnGroup.visible = false;
  burnGroup.userData = { action: 'inspect:burn', label: 'Inspect Thermal Burn (Partial & Full Thickness, Blisters)' };
  interactables.push(burnGroup, burnSleeve);
  g.add(burnGroup);

  // 8B. TRAUMA, HEMORRHAGE & SAM PELVIC BINDER SYSTEM
  const traumaGroup = new THREE.Group();

  // Severe Left Thoracic Contusion (Purplish-Maroon Ecchymosis over Lower Ribs)
  const contusionTex = createCanvasElement(256, 256);
  const cCtx = contusionTex.getContext('2d');
  const cGrad = cCtx.createRadialGradient(128, 128, 20, 128, 128, 120);
  cGrad.addColorStop(0, '#3b0764');
  cGrad.addColorStop(0.55, '#831843');
  cGrad.addColorStop(0.85, '#a16207');
  cGrad.addColorStop(1, 'rgba(0,0,0,0)');
  cCtx.fillStyle = cGrad;
  cCtx.fillRect(0, 0, 256, 256);
  const contusionCanvasTex = new THREE.CanvasTexture(contusionTex);

  const chestContusion = new THREE.Mesh(
    new THREE.PlaneGeometry(0.18, 0.16),
    new THREE.MeshStandardMaterial({ map: contusionCanvasTex, transparent: true, opacity: 0.90, roughness: 0.5 })
  );
  chestContusion.position.set(-0.10, 0.44, 0.33);
  chestContusion.rotation.x = -0.55;
  chestContusion.rotation.z = 0.25;
  traumaGroup.add(chestContusion);

  // Deep Gaping Laceration with Active Crimson Venous Oozing
  const woundGroup = new THREE.Group();
  woundGroup.position.set(0.31, 0.21, 0.65);
  const lacerationBase = new THREE.Mesh(
    new THREE.BoxGeometry(0.016, 0.10, 0.012),
    new THREE.MeshStandardMaterial({ color: 0x3f0505, roughness: 0.15 })
  );
  woundGroup.add(lacerationBase);

  const bloodPoolMat = new THREE.MeshStandardMaterial({ color: 0x991b1b, roughness: 0.08, metalness: 0.15 });
  const bloodTrickle = new THREE.Mesh(new THREE.BoxGeometry(0.024, 0.16, 0.008), bloodPoolMat);
  bloodTrickle.position.set(0, -0.08, 0.005);
  woundGroup.add(bloodTrickle);

  const bloodDrop = new THREE.Mesh(new THREE.SphereGeometry(0.012, 8, 8), bloodPoolMat);
  bloodDrop.position.set(0, -0.17, 0.005);
  woundGroup.add(bloodDrop);
  traumaGroup.add(woundGroup);

  // SAM Pelvic Stabilization Binder (Commercial High-Vis Orange Wrap with Tension Buckle)
  const binderGroup = new THREE.Group();
  binderGroup.position.set(0, 0.16, 0.44);
  const binderStrap = new THREE.Mesh(
    new THREE.BoxGeometry(0.70, 0.11, 0.42),
    new THREE.MeshStandardMaterial({ color: 0xea580c, roughness: 0.65 })
  );
  binderGroup.add(binderStrap);

  const buckle = new THREE.Mesh(
    new THREE.BoxGeometry(0.09, 0.07, 0.04),
    new THREE.MeshStandardMaterial({ color: 0x1e3a8a, roughness: 0.35 })
  );
  buckle.position.set(0, 0.06, 0.20);
  binderGroup.add(buckle);
  traumaGroup.add(binderGroup);

  traumaGroup.visible = false;
  traumaGroup.userData = { action: 'inspect:wound', label: 'Inspect Traumatic Contusions, Gaping Laceration & Pelvic Binder' };
  interactables.push(traumaGroup, chestContusion, woundGroup);
  g.add(traumaGroup);

  // 8C. BEDSIDE EMESIS DISH WITH BILIOUS GASTRIC CONTENTS
  const emesisGroup = new THREE.Group();
  emesisGroup.position.set(0.48, 0.68, -0.2);
  const dish = new THREE.Mesh(
    new THREE.CylinderGeometry(0.09, 0.07, 0.05, 16),
    new THREE.MeshStandardMaterial({ color: 0xe2e8f0, roughness: 0.18, metalness: 0.92 })
  );
  dish.scale.set(1.4, 1.0, 0.85);
  emesisGroup.add(dish);

  // Yellow-green bilious liquid with specular reflection
  const vomitFluid = new THREE.Mesh(
    new THREE.CircleGeometry(0.075, 16),
    new THREE.MeshStandardMaterial({ color: 0x84cc16, roughness: 0.15, metalness: 0.1 })
  );
  vomitFluid.rotation.x = -Math.PI / 2;
  vomitFluid.position.y = 0.02;
  dish.add(vomitFluid);

  emesisGroup.visible = false;
  emesisGroup.userData = { action: 'inspect:emesis', label: 'Inspect Bedside Emesis / Vomitus (Bilious Gastric Fluid)' };
  interactables.push(emesisGroup, dish);
  g.add(emesisGroup);

  // --------------------------------------------------------------------------
  // PATIENT COMPLIANCE & ANIMATION SYSTEM
  // --------------------------------------------------------------------------
  const state = {
    talking: false,
    breathRate: 0.53, // 32 bpm baseline
    oxygenActive: false,
    pulseOxAttached: false,
    blinkTimer: 0,
    isBlinking: false,

    targetTorsoTilt: -0.55,
    currentTorsoTilt: -0.55,
    targetHeadRotY: 0.0,
    currentHeadRotY: 0.0,
    targetJawDrop: 0.0,
    currentJawDrop: 0.0,
    deepBreathFactor: 1.0,
    deepBreathActive: false,
    crtBlanching: false,

    // Advanced Clinical Realism State
    rigorsActive: false,
    respiratoryDistress: false,
    pupilRadius: 11,
    icterus: 0.0,
    flushLevel: 0.0,
    pallorLevel: 0.0,
    pulseBpm: 124,
    radialPulseActive: false,
  };

  function updateTexture() {
    headTexData.tex.dispose();
    headTexData = createPatientHeadTexture(currentPhenotypeKey, {
      cyanosis: currentCyanosis,
      diaphoresis: currentDiaphoresis,
      eyesClosed: state.isBlinking,
      mouthOpen,
      sootLevel,
      woundLevel,
      pupilRadius: state.pupilRadius,
      icterus: state.icterus,
      flushLevel: state.flushLevel,
      pallorLevel: state.pallorLevel,
    });
    skinMat.map = headTexData.tex;
    skinMat.needsUpdate = true;
  }

  function setPhenotype(key) {
    if (!PATIENT_PHENOTYPES[key]) return;
    currentPhenotypeKey = key;
    const p = PATIENT_PHENOTYPES[key];
    bodySkinColor.set(p.skinBase);
    bodySkinMat.color.set(p.skinBase);
    bodySkinMat.needsUpdate = true;
    hairMat.color.set(p.hairColor);
    hairMat.needsUpdate = true;
    browMat.color.set(p.browColor || p.hairColor);
    browMat.needsUpdate = true;
    lowerLipMesh.material.color.set(p.lipColor);
    lowerLipMesh.material.needsUpdate = true;
    if (eyeLeft?.eyelidM) eyeLeft.eyelidM.color.set(p.skinBase);
    if (eyeRight?.eyelidM) eyeRight.eyelidM.color.set(p.skinBase);
    if (eyeLeft?.iris?.material) eyeLeft.iris.material.color.set(p.eyeColor);
    if (eyeRight?.iris?.material) eyeRight.iris.material.color.set(p.eyeColor);
    hairBackBun.visible = p.sex === 'female';
    updateTexture();
  }

  const patientRig = {
    group: g,
    proceduralBodyRoot,
    setProceduralBodyVisible(visible = true) {
      proceduralBodyRoot.visible = Boolean(visible);
    },
    getPhenotype: () => currentPhenotypeKey,
    getInternalState: () => ({
      ...state,
      cyanosis: currentCyanosis,
      diaphoresis: currentDiaphoresis,
      mouthOpen,
      sootLevel,
      woundLevel,
    }),
    setPhenotype,
    setTalking(v) { state.talking = !!v; },
    setVisemeJawDrop(drop = 0.0) {
      state.targetJawDrop = Math.max(0.0, Math.min(0.06, Number(drop) || 0.0));
      mouthOpen = state.targetJawDrop > 0.010;
      oralCavityMesh.visible = mouthOpen;
      oralCavityMesh.scale.y = 0.25 + state.targetJawDrop * 12.0;
    },
    setExpressionState({ lidSquint = 0.0, jawDrop = 0.0, browFurrow = 0.0 } = {}) {
      state.targetJawDrop = jawDrop;
      mouthOpen = jawDrop > 0.015;
      oralCavityMesh.visible = mouthOpen;
      const lidAngle = NATURAL_UPPER_LID_ANGLE + Math.min(1.0, Math.max(0.0, lidSquint)) * 0.52;
      if (eyeLeft?.upperLid) eyeLeft.upperLid.rotation.x = lidAngle;
      if (eyeRight?.upperLid) eyeRight.upperLid.rotation.x = lidAngle;
      const f = Math.min(1.0, Math.max(0.0, browFurrow));
      browLeft.rotation.z = -f * 0.16;
      browRight.rotation.z = f * 0.16;
      browLeft.position.y = -f * 0.004;
      browRight.position.y = -f * 0.004;
      state.browFurrow = browFurrow;
      updateTexture();
    },
    setGazeVector({ yaw = 0.0, pitch = 0.0, eyesClosed = false } = {}) {
      state.targetHeadRotY = yaw * 0.45;
      if (eyeLeft?.eyeG) {
        eyeLeft.eyeG.rotation.y = yaw * 0.35;
        eyeLeft.eyeG.rotation.x = -pitch * 0.30;
      }
      if (eyeRight?.eyeG) {
        eyeRight.eyeG.rotation.y = yaw * 0.35;
        eyeRight.eyeG.rotation.x = -pitch * 0.30;
      }
      if (eyesClosed) {
        if (eyeLeft?.upperLid) eyeLeft.upperLid.rotation.x = -0.15;
        if (eyeRight?.upperLid) eyeRight.upperLid.rotation.x = -0.15;
      }
    },
    setRespiratoryPatternState({ pattern = 'normal_vesicular', respiratoryDistress = false, deepFactor = 1.0 } = {}) {
      state.respiratoryPattern = pattern;
      state.respiratoryDistress = Boolean(respiratoryDistress);
      state.deepBreathFactor = Number(deepFactor) || 1.0;
    },
    setTorsoTilt(tiltRadians = -0.55) {
      state.targetTorsoTilt = Number(tiltRadians);
    },
    setRigors(active = false) {
      state.rigorsActive = Boolean(active);
    },
    setRestlessness(level = 0.0) {
      state.restlessnessLevel = Math.min(1.0, Math.max(0.0, Number(level) || 0.0));
    },
    triggerCoughBout() {
      state.targetTorsoTilt = -0.30;
      state.targetJawDrop = 0.035;
      state.deepBreathFactor = 1.35;
      setTimeout(() => {
        state.targetTorsoTilt = -0.55;
        state.targetJawDrop = 0.0;
        state.deepBreathFactor = 1.0;
      }, 1200);
    },
    setPhysiologyAppearance({
      cyanosis,
      diaphoresis,
      pallorLevel,
      flushLevel,
      rigorsActive,
      pulseBpm,
      respiratoryDistress,
    } = {}) {
      if (typeof cyanosis === 'number') currentCyanosis = Math.min(1.0, Math.max(0.0, cyanosis));
      if (typeof diaphoresis === 'number') {
        currentDiaphoresis = Math.min(1.0, Math.max(0.0, diaphoresis));
        skinMat.roughness = 0.56 - currentDiaphoresis * 0.28;
        skinMat.clearcoat = 0.08 + currentDiaphoresis * 0.58;
      }
      if (typeof pallorLevel === 'number') state.pallorLevel = Math.min(1.0, Math.max(0.0, pallorLevel));
      if (typeof flushLevel === 'number') state.flushLevel = Math.min(1.0, Math.max(0.0, flushLevel));
      if (typeof rigorsActive === 'boolean') state.rigorsActive = rigorsActive;
      if (typeof pulseBpm === 'number' && Number.isFinite(pulseBpm)) state.pulseBpm = pulseBpm;
      if (typeof respiratoryDistress === 'boolean') state.respiratoryDistress = respiratoryDistress;
      updateTexture();
    },
    setBreathing(rr) {
      const val = typeof rr === 'number' ? rr : 32;
      state.breathRate = Math.min(1.0, Math.max(0.2, val / 60));
    },
    setOxygen(active) {
      state.oxygenActive = !!active;
      o2MaskMesh.visible = !!active;
      currentCyanosis = active ? 0.0 : 0.85;
      updateTexture();
    },
    setPulseOx(attached) {
      state.pulseOxAttached = !!attached;
      oxClip.visible = !!attached;
    },
    setCyanosis(val) {
      currentCyanosis = Math.min(1.0, Math.max(0.0, val));
      updateTexture();
    },
    setDiaphoresis(val) {
      currentDiaphoresis = Math.min(1.0, Math.max(0.0, val));
      skinMat.roughness = 0.56 - currentDiaphoresis * 0.28;
      skinMat.clearcoat = 0.08 + currentDiaphoresis * 0.58;
      updateTexture();
    },
    setTraumaVisual(type) {
      burnGroup.visible = (type === 'burn');
      traumaGroup.visible = (type === 'trauma');
      emesisGroup.visible = (type === 'vomit');
      sootLevel = (type === 'burn') ? 0.95 : 0.0;
      woundLevel = (type === 'trauma') ? 0.90 : 0.0;

      if (type === 'trauma') {
        state.pallorLevel = 0.75;
        state.flushLevel = 0.0;
        state.icterus = 0.0;
        state.rigorsActive = false;
        state.respiratoryDistress = false;
        state.pulseBpm = 122;
      } else if (type === 'burn') {
        state.pallorLevel = 0.20;
        state.flushLevel = 0.35;
        state.icterus = 0.0;
        state.rigorsActive = false;
        state.respiratoryDistress = true;
        state.pulseBpm = 118;
      } else if (type === 'malaria') {
        state.pallorLevel = 0.0;
        state.flushLevel = 0.85;
        state.icterus = 0.45;
        state.rigorsActive = true;
        state.respiratoryDistress = false;
        state.pulseBpm = 108;
      } else if (type === 'vomit') {
        state.pallorLevel = 0.45;
        state.flushLevel = 0.0;
        state.icterus = 0.0;
        state.rigorsActive = false;
        state.respiratoryDistress = false;
        state.pulseBpm = 100;
      } else {
        state.pallorLevel = 0.0;
        state.flushLevel = 0.30;
        state.icterus = 0.0;
        state.rigorsActive = false;
        state.respiratoryDistress = true;
        currentCyanosis = state.oxygenActive ? 0.0 : 0.75;
        currentDiaphoresis = 0.85;
        state.pulseBpm = 124;
      }
      updateTexture();
    },

    // Clinical Compliance Manoeuvres
    takeDeepBreath() {
      state.deepBreathActive = true;
      state.deepBreathFactor = 1.35;
      setTimeout(() => {
        state.deepBreathActive = false;
        state.deepBreathFactor = 1.0;
      }, 2500);
    },

    openMouth() {
      mouthOpen = true;
      state.targetJawDrop = 0.045;
      updateTexture();
      setTimeout(() => {
        mouthOpen = false;
        state.targetJawDrop = 0.0;
        updateTexture();
      }, 3500);
    },

    turnHead(direction = 'left') {
      state.targetHeadRotY = (direction === 'left') ? 0.65 : -0.65;
      setTimeout(() => {
        state.targetHeadRotY = 0.0;
      }, 5000);
    },

    sitForward() {
      state.targetTorsoTilt = -0.10;
      postNodes.forEach((n) => { n.visible = true; });
    },

    lieBack() {
      state.targetTorsoTilt = -0.55;
    },

    squeezeFingers() {
      handRightGroup.scale.set(0.85, 0.85, 0.85);
      setTimeout(() => {
        handRightGroup.scale.set(1.0, 1.0, 1.0);
      }, 1500);
    },

    testCapillaryRefill() {
      state.crtBlanching = true;
      nailMat.color.set('#ffffff');
      setTimeout(() => {
        nailMat.color.set('#fbcfe8');
        state.crtBlanching = false;
      }, 1800);
    },

    // Interactive Clinical Examination Actions
    shinePenlight() {
      // Direct & Consensual pupillary light reflex: sharp constriction from 11px to 3.5px
      state.pupilRadius = 4.0;
      updateTexture();
      if (eyeLeft?.pupil) eyeLeft.pupil.scale.set(0.4, 0.4, 1);
      if (eyeRight?.pupil) eyeRight.pupil.scale.set(0.4, 0.4, 1);
      setTimeout(() => {
        state.pupilRadius = 11.0;
        updateTexture();
        if (eyeLeft?.pupil) eyeLeft.pupil.scale.set(1.0, 1.0, 1);
        if (eyeRight?.pupil) eyeRight.pupil.scale.set(1.0, 1.0, 1);
      }, 2400);
    },

    palpateRadialPulse() {
      state.radialPulseActive = true;
      setTimeout(() => { state.radialPulseActive = false; }, 4000);
    },

    checkTemperature() {
      return {
        temp: currentDiaphoresis > 0.5 ? '39.1 °C (Pyrexial / Hot to touch)' : '36.8 °C (Normothermic)',
        sweat: currentDiaphoresis > 0.5 ? 'Marked Diaphoresis (Cold Sweats)' : 'Dry skin',
      };
    },

    checkEdema() {
      return { pitting: 'Pre-tibial assessment: Grade 2+ pitting indentation (~3mm depth) on lower shin.' };
    },

    // Acute visceral/somatic pain grimace & wince reflex (Abdominal palpation / wound touch)
    triggerPainWince() {
      state.isWincing = true;
      state.winceTimer = 0;
      state.targetTorsoTilt = -0.42; // Tense and curl slightly
      state.targetHeadRotY = -0.35; // Turn head away from palpation
      state.targetJawDrop = 0.025; // Clench jaw
      if (eyeLeft?.upperLid) eyeLeft.upperLid.rotation.x = -0.2; // Squeeze eyes
      if (eyeRight?.upperLid) eyeRight.upperLid.rotation.x = -0.2;
    },

    // Frame update loop
    update(t) {
      state.currentTorsoTilt += (state.targetTorsoTilt - state.currentTorsoTilt) * 0.06;
      torsoGroup.rotation.x = state.currentTorsoTilt;

      state.currentHeadRotY += (state.targetHeadRotY - state.currentHeadRotY) * 0.08;
      headGroup.rotation.y = state.currentHeadRotY + (state.talking ? Math.sin(t * 3) * 0.04 : Math.sin(t * 0.6) * 0.015);

      state.currentJawDrop += (state.targetJawDrop - state.currentJawDrop) * 0.14;
      jawGroup.position.y = -0.048 - state.currentJawDrop * 0.45;
      oralCavityMesh.visible = state.currentJawDrop > 0.008 || mouthOpen;

      // Keep sculpted head anchored smoothly to the top of the tilting torso & neck
      const tiltDelta = state.currentTorsoTilt - (-0.55);
      headGroup.position.y = 0.83 + Math.sin(-tiltDelta) * 0.06;
      headGroup.position.z = 0.032 + tiltDelta * 0.22;

      // Pain grimace recovery
      if (state.isWincing) {
        state.winceTimer = (state.winceTimer || 0) + 0.016;
        if (state.winceTimer > 1.8) {
          state.isWincing = false;
          state.targetTorsoTilt = -0.55;
          state.targetHeadRotY = 0;
          state.targetJawDrop = 0;
          if (eyeLeft?.upperLid) eyeLeft.upperLid.rotation.x = NATURAL_UPPER_LID_ANGLE;
          if (eyeRight?.upperLid) eyeRight.upperLid.rotation.x = NATURAL_UPPER_LID_ANGLE;
        }
      }

      // Rhythmic Radial Artery Pulse Wave
      if (radialPulseAnimMesh) {
        const pulsePhase = Math.sin(t * (state.pulseBpm / 60) * Math.PI * 2);
        const pulseScale = 1.0 + Math.max(0, pulsePhase) * (state.radialPulseActive ? 0.65 : 0.22);
        radialPulseAnimMesh.scale.set(pulseScale, pulseScale, 1);
      }

      // Febrile Rigors / Shivering Tremor (8-10 Hz high-frequency oscillation during malaria/chills)
      if (state.rigorsActive) {
        const rigorJitter = Math.sin(t * 52) * 0.0035;
        torsoGroup.position.x = rigorJitter;
        headGroup.position.x = rigorJitter * 0.6;
      } else {
        torsoGroup.position.x = 0;
        headGroup.position.x = 0;
      }

      // Thoracic respiratory motion (chest heave with accessory muscle use)
      const breathPhase = Math.sin(t * Math.PI * 2 * state.breathRate);
      const distressBoost = state.respiratoryDistress ? 1.45 : 1.0;
      const expansion = (1 + breathPhase * 0.05 * distressBoost) * state.deepBreathFactor;
      torsoGroup.scale.set(expansion, 1 + breathPhase * 0.035 * distressBoost, expansion);
      torsoGroup.position.y = 0.45 + breathPhase * 0.015 * state.deepBreathFactor * distressBoost;

      // JVP pulse wave
      const jvpPulse = (Math.sin(t * 12) + Math.sin(t * 24)) * 0.002;
      jvpVein.scale.set(1 + jvpPulse * 20, 1, 1 + jvpPulse * 20);

      // Natural 3D anatomical eye blink animation on the GPU
      state.blinkTimer += 0.016;
      if (state.blinkTimer > 3.8 && !state.isBlinking) {
        state.isBlinking = true;
      }
      if (state.isBlinking) {
        const blinkProgress = (state.blinkTimer - 3.8) / 0.16;
        if (blinkProgress <= 1.0) {
          const closeAngle = -Math.PI / 2.3 + Math.sin(blinkProgress * Math.PI) * 1.15;
          if (eyeLeft?.upperLid) eyeLeft.upperLid.rotation.x = closeAngle;
          if (eyeRight?.upperLid) eyeRight.upperLid.rotation.x = closeAngle;
        } else {
          state.isBlinking = false;
          state.blinkTimer = Math.random() * 0.8;
          if (eyeLeft?.upperLid) eyeLeft.upperLid.rotation.x = -Math.PI / 2.3;
          if (eyeRight?.upperLid) eyeRight.upperLid.rotation.x = -Math.PI / 2.3;
        }
      }
    },
  };

  patientRig.controller = new DigitalHumanController(patientRig, {
    initialAppearanceId: initialPhenotype,
  });

  return patientRig;
}
