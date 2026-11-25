import React, { useEffect, useRef } from 'react';
import * as THREE from 'three';

/**
 * Procedural 3D Canvas component rendering a realistic medical student wearing a sleek
 * clinical VR headset, surrounded by floating holographic ECG ribbons, vital telemetry chips,
 * and atmospheric hospital lighting with smooth mouse-tracking head parallax and breathing.
 */
export default function MedicalStudentVrBackground({ className = '' }) {
    const mountRef = useRef(null);

    useEffect(() => {
        const container = mountRef.current;
        if (!container) return;

        let width = container.clientWidth || window.innerWidth;
        let height = container.clientHeight || window.innerHeight;

        // Scene, Camera, Renderer
        const scene = new THREE.Scene();
        scene.fog = new THREE.FogExp2(0x070d18, 0.08);

        const camera = new THREE.PerspectiveCamera(42, width / height, 0.1, 50);
        camera.position.set(0, 1.25, 3.4);

        let renderer;
        try {
            renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, powerPreference: 'high-performance' });
        } catch {
            return;
        }

        renderer.setSize(width, height);
        renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.5));
        renderer.toneMapping = THREE.ACESFilmicToneMapping;
        renderer.toneMappingExposure = 1.15;
        container.appendChild(renderer.domElement);

        // --- Lighting ---
        const ambientLight = new THREE.AmbientLight(0x0e1b2f, 1.2);
        scene.add(ambientLight);

        // Key light: crisp cool clinical light from upper right
        const keyLight = new THREE.DirectionalLight(0x38bdf8, 2.2);
        keyLight.position.set(2.5, 3.2, 2.8);
        scene.add(keyLight);

        // Fill light: soft medical violet / deep blue from left
        const fillLight = new THREE.DirectionalLight(0x6366f1, 1.4);
        fillLight.position.set(-2.8, 1.8, 2.0);
        scene.add(fillLight);

        // Rim / Back light: electric cyan edge highlight on shoulders and VR headset
        const rimLight = new THREE.DirectionalLight(0x00f0ff, 3.5);
        rimLight.position.set(0, 2.4, -2.6);
        scene.add(rimLight);

        // Headset visor glow point light
        const visorGlowLight = new THREE.PointLight(0x00f2fe, 1.8, 2.5);
        visorGlowLight.position.set(0, 1.45, 0.7);
        scene.add(visorGlowLight);

        // --- Materials ---
        const skinMat = new THREE.MeshStandardMaterial({
            color: 0xd4a373,
            roughness: 0.65,
            metalness: 0.05,
        });

        const coatMat = new THREE.MeshStandardMaterial({
            color: 0xf8fafc,
            roughness: 0.5,
            metalness: 0.08,
        });

        const scrubsMat = new THREE.MeshStandardMaterial({
            color: 0x0284c7, // Hospital surgical blue
            roughness: 0.6,
            metalness: 0.05,
        });

        const darkTrimMat = new THREE.MeshStandardMaterial({
            color: 0x0369a1,
            roughness: 0.7,
        });

        const headsetBodyMat = new THREE.MeshStandardMaterial({
            color: 0x0f172a, // Deep obsidian black
            roughness: 0.35,
            metalness: 0.45,
        });

        const visorGlassMat = new THREE.MeshPhysicalMaterial({
            color: 0x020617,
            roughness: 0.1,
            metalness: 0.85,
            transparent: true,
            opacity: 0.92,
            reflectivity: 0.9,
            clearcoat: 1.0,
            clearcoatRoughness: 0.1,
        });

        const visorGlowMat = new THREE.MeshStandardMaterial({
            color: 0x00e5ff,
            emissive: 0x00e5ff,
            emissiveIntensity: 2.8,
            roughness: 0.2,
        });

        const chromeMat = new THREE.MeshStandardMaterial({
            color: 0xe2e8f0,
            roughness: 0.15,
            metalness: 0.95,
        });

        const stethoscopeRubberMat = new THREE.MeshStandardMaterial({
            color: 0x1e293b,
            roughness: 0.75,
            metalness: 0.1,
        });

        const strapMat = new THREE.MeshStandardMaterial({
            color: 0x1e293b,
            roughness: 0.85,
            metalness: 0.05,
        });

        // --- Root Character Group ---
        const studentGroup = new THREE.Group();
        studentGroup.position.set(0, -0.4, 0);
        scene.add(studentGroup);

        // 1. Torso & Scrubs
        const torsoGroup = new THREE.Group();
        studentGroup.add(torsoGroup);

        // Inner scrub chest
        const chestGeom = new THREE.CylinderGeometry(0.48, 0.44, 0.85, 20);
        const chestMesh = new THREE.Mesh(chestGeom, scrubsMat);
        chestMesh.position.set(0, 0.45, 0);
        chestMesh.scale.set(1.0, 1.0, 0.62);
        torsoGroup.add(chestMesh);

        // V-Neck scrub collar
        const vNeckGeom = new THREE.ConeGeometry(0.18, 0.28, 4);
        const vNeckMesh = new THREE.Mesh(vNeckGeom, skinMat);
        vNeckMesh.rotation.x = Math.PI;
        vNeckMesh.rotation.y = Math.PI / 4;
        vNeckMesh.position.set(0, 0.78, 0.28);
        vNeckMesh.scale.set(1.2, 1.0, 0.4);
        torsoGroup.add(vNeckMesh);

        // Scrub collar trim
        const trimGeom = new THREE.TorusGeometry(0.18, 0.02, 8, 16, Math.PI);
        const trimMesh = new THREE.Mesh(trimGeom, darkTrimMat);
        trimMesh.rotation.x = Math.PI / 2 + 0.3;
        trimMesh.position.set(0, 0.76, 0.26);
        torsoGroup.add(trimMesh);

        // White Clinical Consultation Coat (draped over shoulders)
        const leftCoatGeom = new THREE.CylinderGeometry(0.24, 0.26, 0.82, 16, 1, false, 0, Math.PI * 1.15);
        const leftCoatMesh = new THREE.Mesh(leftCoatGeom, coatMat);
        leftCoatMesh.position.set(-0.32, 0.44, 0.04);
        leftCoatMesh.rotation.y = 0.4;
        leftCoatMesh.scale.set(1.05, 1.0, 0.65);
        torsoGroup.add(leftCoatMesh);

        const rightCoatMesh = leftCoatMesh.clone();
        rightCoatMesh.position.set(0.32, 0.44, 0.04);
        rightCoatMesh.rotation.y = Math.PI - 0.4;
        torsoGroup.add(rightCoatMesh);

        // Coat Lapels
        const lapelGeom = new THREE.BoxGeometry(0.08, 0.42, 0.04);
        const leftLapel = new THREE.Mesh(lapelGeom, coatMat);
        leftLapel.position.set(-0.19, 0.58, 0.29);
        leftLapel.rotation.z = -0.22;
        leftLapel.rotation.y = 0.15;
        torsoGroup.add(leftLapel);

        const rightLapel = leftLapel.clone();
        rightLapel.position.set(0.19, 0.58, 0.29);
        rightLapel.rotation.z = 0.22;
        rightLapel.rotation.y = -0.15;
        torsoGroup.add(rightLapel);

        // ID Badge & Lanyard
        const badgeGeom = new THREE.BoxGeometry(0.1, 0.15, 0.008);
        const badgeMat = new THREE.MeshStandardMaterial({ color: 0xffffff, roughness: 0.3 });
        const badgeMesh = new THREE.Mesh(badgeGeom, badgeMat);
        badgeMesh.position.set(0.22, 0.46, 0.32);
        badgeMesh.rotation.y = -0.15;
        badgeMesh.rotation.z = 0.05;
        torsoGroup.add(badgeMesh);

        // Badge clip & photo stripe
        const badgeStripeGeom = new THREE.BoxGeometry(0.08, 0.035, 0.002);
        const badgeStripeMat = new THREE.MeshBasicMaterial({ color: 0x0ea5e9 });
        const badgeStripeMesh = new THREE.Mesh(badgeStripeGeom, badgeStripeMat);
        badgeStripeMesh.position.set(0, 0.045, 0.005);
        badgeMesh.add(badgeStripeMesh);

        // Shoulders / Deltoids
        const leftShoulderGeom = new THREE.SphereGeometry(0.18, 16, 14);
        const leftShoulder = new THREE.Mesh(leftShoulderGeom, coatMat);
        leftShoulder.position.set(-0.52, 0.72, 0.02);
        leftShoulder.scale.set(1.0, 1.1, 0.85);
        torsoGroup.add(leftShoulder);

        const rightShoulder = leftShoulder.clone();
        rightShoulder.position.set(0.52, 0.72, 0.02);
        torsoGroup.add(rightShoulder);

        // Upper arms
        const armGeom = new THREE.CylinderGeometry(0.14, 0.12, 0.65, 14);
        const leftArm = new THREE.Mesh(armGeom, coatMat);
        leftArm.position.set(-0.55, 0.35, 0.02);
        leftArm.rotation.z = 0.18;
        torsoGroup.add(leftArm);

        const rightArm = leftArm.clone();
        rightArm.position.set(0.55, 0.35, 0.02);
        rightArm.rotation.z = -0.18;
        torsoGroup.add(rightArm);

        // Stethoscope Tubing (Curved 3D spline draped over neck)
        const stethCurve = new THREE.CatmullRomCurve3([
            new THREE.Vector3(-0.12, 0.96, 0.08),  // Left neck
            new THREE.Vector3(-0.25, 0.82, 0.18),  // Left clavicle
            new THREE.Vector3(-0.22, 0.62, 0.28),  // Left mid-chest
            new THREE.Vector3(-0.06, 0.44, 0.32),  // Junction
            new THREE.Vector3(0.0, 0.36, 0.33),    // Chestpiece anchor
            new THREE.Vector3(0.06, 0.44, 0.32),   // Junction right
            new THREE.Vector3(0.22, 0.62, 0.28),   // Right mid-chest
            new THREE.Vector3(0.25, 0.82, 0.18),   // Right clavicle
            new THREE.Vector3(0.12, 0.96, 0.08),   // Right neck
        ]);
        const stethGeom = new THREE.TubeGeometry(stethCurve, 40, 0.014, 8, false);
        const stethMesh = new THREE.Mesh(stethGeom, stethoscopeRubberMat);
        torsoGroup.add(stethMesh);

        // Stethoscope Dual-Sided Chestpiece (Diaphragm + Bell)
        const chestpieceGeom = new THREE.CylinderGeometry(0.052, 0.052, 0.024, 24);
        const chestpieceMesh = new THREE.Mesh(chestpieceGeom, chromeMat);
        chestpieceMesh.rotation.x = Math.PI / 2 + 0.1;
        chestpieceMesh.position.set(0.0, 0.35, 0.33);
        torsoGroup.add(chestpieceMesh);

        const rimGeom = new THREE.TorusGeometry(0.052, 0.006, 8, 24);
        const rimMesh = new THREE.Mesh(rimGeom, stethoscopeRubberMat);
        rimMesh.rotation.x = Math.PI / 2 + 0.1;
        rimMesh.position.set(0.0, 0.35, 0.342);
        torsoGroup.add(rimMesh);

        // 2. Neck
        const neckGeom = new THREE.CylinderGeometry(0.14, 0.16, 0.28, 16);
        const neckMesh = new THREE.Mesh(neckGeom, skinMat);
        neckMesh.position.set(0, 0.92, 0.02);
        studentGroup.add(neckMesh);

        // 3. Head & VR Headset Group (Rotates with mouse tracking)
        const headGroup = new THREE.Group();
        headGroup.position.set(0, 1.05, 0.02);
        studentGroup.add(headGroup);

        // Head Base
        const headGeom = new THREE.SphereGeometry(0.26, 24, 22);
        const headMesh = new THREE.Mesh(headGeom, skinMat);
        headMesh.position.set(0, 0.22, 0.0);
        headMesh.scale.set(0.92, 1.08, 0.98);
        headGroup.add(headMesh);

        // Chin & Jawline
        const jawGeom = new THREE.CylinderGeometry(0.13, 0.16, 0.16, 16);
        const jawMesh = new THREE.Mesh(jawGeom, skinMat);
        jawMesh.position.set(0, 0.06, 0.08);
        jawMesh.scale.set(0.95, 1.0, 0.85);
        headGroup.add(jawMesh);

        // Ears
        const earGeom = new THREE.BoxGeometry(0.04, 0.1, 0.06);
        const leftEar = new THREE.Mesh(earGeom, skinMat);
        leftEar.position.set(-0.25, 0.22, -0.02);
        leftEar.rotation.y = 0.2;
        headGroup.add(leftEar);

        const rightEar = leftEar.clone();
        rightEar.position.set(0.25, 0.22, -0.02);
        rightEar.rotation.y = -0.2;
        headGroup.add(rightEar);

        // Subtle Hair (Crown and back of neck)
        const hairMat = new THREE.MeshStandardMaterial({ color: 0x18181b, roughness: 0.9 });
        const hairTopGeom = new THREE.SphereGeometry(0.27, 20, 16, 0, Math.PI * 2, 0, Math.PI / 2);
        const hairTop = new THREE.Mesh(hairTopGeom, hairMat);
        hairTop.position.set(0, 0.25, -0.01);
        hairTop.scale.set(0.95, 1.1, 1.02);
        headGroup.add(hairTop);

        // --- SLEEK MODERN CLINICAL VR HEADSET ---
        const headsetGroup = new THREE.Group();
        headsetGroup.position.set(0, 0.24, 0.12);
        headGroup.add(headsetGroup);

        // Curved Main Enclosure / Housing
        const visorHousingGeom = new THREE.BoxGeometry(0.42, 0.20, 0.22);
        const visorHousing = new THREE.Mesh(visorHousingGeom, headsetBodyMat);
        visorHousing.position.set(0, 0, 0.12);
        visorHousing.scale.set(1.0, 0.92, 1.0);
        headsetGroup.add(visorHousing);

        // Sleek Polycarbonate Curved Front Shield
        const visorShieldGeom = new THREE.CylinderGeometry(0.24, 0.24, 0.18, 28, 1, false, -Math.PI / 2.5, Math.PI / 1.25);
        const visorShield = new THREE.Mesh(visorShieldGeom, visorGlassMat);
        visorShield.rotation.y = Math.PI / 2;
        visorShield.position.set(0, 0, 0.22);
        visorShield.scale.set(0.72, 1.0, 0.88);
        headsetGroup.add(visorShield);

        // Glowing Holographic Scanline Visor Strip
        const glowStripGeom = new THREE.BoxGeometry(0.38, 0.022, 0.02);
        const glowStripMesh = new THREE.Mesh(glowStripGeom, visorGlowMat);
        glowStripMesh.position.set(0, 0.005, 0.245);
        headsetGroup.add(glowStripMesh);

        // Dual Optical Tracking Sensor Bezels (Left & Right cameras)
        const sensorGeom = new THREE.CylinderGeometry(0.024, 0.024, 0.01, 16);
        const leftSensor = new THREE.Mesh(sensorGeom, chromeMat);
        leftSensor.rotation.x = Math.PI / 2;
        leftSensor.position.set(-0.12, -0.045, 0.24);
        headsetGroup.add(leftSensor);

        const leftLens = new THREE.Mesh(new THREE.CircleGeometry(0.018, 16), visorGlowMat);
        leftLens.position.set(-0.12, -0.045, 0.246);
        headsetGroup.add(leftLens);

        const rightSensor = leftSensor.clone();
        rightSensor.position.set(0.12, -0.045, 0.24);
        headsetGroup.add(rightSensor);

        const rightLens = leftLens.clone();
        rightLens.position.set(0.12, -0.045, 0.246);
        headsetGroup.add(rightLens);

        // Headset Temple Straps (Wrapping around head)
        const sideStrapGeom = new THREE.BoxGeometry(0.04, 0.06, 0.38);
        const leftStrap = new THREE.Mesh(sideStrapGeom, strapMat);
        leftStrap.position.set(-0.24, 0, -0.05);
        headsetGroup.add(leftStrap);

        const rightStrap = leftStrap.clone();
        rightStrap.position.set(0.24, 0, -0.05);
        headsetGroup.add(rightStrap);

        // Back cranium cradle strap
        const backCradleGeom = new THREE.TorusGeometry(0.24, 0.03, 8, 20, Math.PI * 0.85);
        const backCradle = new THREE.Mesh(backCradleGeom, strapMat);
        backCradle.rotation.x = Math.PI / 2;
        backCradle.rotation.z = Math.PI * 0.58;
        backCradle.position.set(0, 0, -0.16);
        headsetGroup.add(backCradle);

        // Top Crown Strap
        const topStrapGeom = new THREE.BoxGeometry(0.06, 0.02, 0.32);
        const topStrap = new THREE.Mesh(topStrapGeom, strapMat);
        topStrap.position.set(0, 0.16, 0.0);
        headsetGroup.add(topStrap);

        // Spatial Audio Cups
        const earCupGeom = new THREE.CylinderGeometry(0.05, 0.05, 0.025, 16);
        const leftCup = new THREE.Mesh(earCupGeom, headsetBodyMat);
        leftCup.rotation.z = Math.PI / 2;
        leftCup.position.set(-0.27, 0, -0.06);
        headsetGroup.add(leftCup);

        const rightCup = leftCup.clone();
        rightCup.position.set(0.27, 0, -0.06);
        headsetGroup.add(rightCup);

        // WebXR Status Beacon LED (Temple pulse)
        const beaconGeom = new THREE.SphereGeometry(0.012, 12, 12);
        const beaconMat = new THREE.MeshBasicMaterial({ color: 0x10b981 });
        const beaconMesh = new THREE.Mesh(beaconGeom, beaconMat);
        beaconMesh.position.set(0.23, 0.05, 0.18);
        headsetGroup.add(beaconMesh);

        // --- FLOATING HOLOGRAPHIC 3D ECG RIBBON ---
        const ecgPoints = [];
        const ecgSegments = 160;
        for (let i = 0; i < ecgSegments; i++) {
            const u = (i / ecgSegments) * Math.PI * 2;
            const x = Math.cos(u) * 1.5;
            const z = Math.sin(u) * 0.95 - 0.1;
            // Procedural ECG cardiac cycle bump
            let y = 1.1 + Math.sin(u * 2) * 0.12;
            const cyclePhase = (i % 32) / 32;
            if (cyclePhase > 0.35 && cyclePhase < 0.42) {
                y += 0.08 * Math.sin((cyclePhase - 0.35) / 0.07 * Math.PI); // P wave
            } else if (cyclePhase >= 0.46 && cyclePhase < 0.50) {
                y -= 0.06; // Q dip
            } else if (cyclePhase >= 0.50 && cyclePhase < 0.54) {
                y += 0.38; // R peak
            } else if (cyclePhase >= 0.54 && cyclePhase < 0.58) {
                y -= 0.10; // S drop
            } else if (cyclePhase >= 0.64 && cyclePhase < 0.74) {
                y += 0.12 * Math.sin((cyclePhase - 0.64) / 0.10 * Math.PI); // T wave
            }
            ecgPoints.push(new THREE.Vector3(x, y, z));
        }

        const ecgCurve = new THREE.CatmullRomCurve3(ecgPoints, true);
        const ecgGeom = new THREE.TubeGeometry(ecgCurve, 200, 0.008, 6, true);
        const ecgMat = new THREE.MeshBasicMaterial({
            color: 0x00f2fe,
            transparent: true,
            opacity: 0.75,
            wireframe: false,
        });
        const ecgMesh = new THREE.Mesh(ecgGeom, ecgMat);
        scene.add(ecgMesh);

        // --- FLOATING TELEMETRY CHIPS / BADGES (Sprite Canvas Textures) ---
        function createHoloBadge(text1, text2, icon, accentColor = '#00f2fe') {
            const canvas = document.createElement('canvas');
            canvas.width = 384;
            canvas.height = 128;
            const ctx = canvas.getContext('2d');

            // Glass background
            ctx.fillStyle = 'rgba(7, 18, 38, 0.82)';
            ctx.beginPath();
            ctx.roundRect(10, 10, 364, 108, 16);
            ctx.fill();

            // Accent border
            ctx.lineWidth = 3;
            ctx.strokeStyle = accentColor;
            ctx.stroke();

            // Glowing corner accents
            ctx.fillStyle = accentColor;
            ctx.fillRect(10, 10, 12, 4);
            ctx.fillRect(10, 10, 4, 12);
            ctx.fillRect(362, 10, 12, 4);
            ctx.fillRect(370, 10, 4, 12);

            // Icon
            ctx.font = '36px sans-serif';
            ctx.fillText(icon, 30, 75);

            // Text 1 (Header/Value)
            ctx.fillStyle = '#ffffff';
            ctx.font = 'bold 28px -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif';
            ctx.fillText(text1, 85, 58);

            // Text 2 (Subtext / Status)
            ctx.fillStyle = accentColor;
            ctx.font = '600 18px monospace';
            ctx.fillText(text2, 85, 92);

            const tex = new THREE.CanvasTexture(canvas);
            tex.needsUpdate = true;

            const spriteMat = new THREE.SpriteMaterial({ map: tex, transparent: true, opacity: 0.88 });
            const sprite = new THREE.Sprite(spriteMat);
            sprite.scale.set(0.72, 0.24, 1);
            return sprite;
        }

        const badge1 = createHoloBadge('ECG: 72 bpm', 'SINUS RHYTHM [N]', '❤️', '#10b981');
        badge1.position.set(-1.42, 1.62, 0.6);
        scene.add(badge1);

        const badge2 = createHoloBadge('SpO2 99%', 'ROOM AIR [98-100]', '🫁', '#00f2fe');
        badge2.position.set(1.42, 1.55, 0.5);
        scene.add(badge2);

        const badge3 = createHoloBadge('NIBP 120/80', 'MAP: 93 mmHg', '🩺', '#38bdf8');
        badge3.position.set(-1.35, 0.72, 0.9);
        scene.add(badge3);

        const badge4 = createHoloBadge('XR 90 FPS', '6-DoF SPATIAL RIG', '🥽', '#a855f7');
        badge4.position.set(1.35, 0.78, 0.8);
        scene.add(badge4);

        // --- AMBIENT FLOATING LIGHT PARTICLES ---
        const particleCount = 120;
        const particleGeom = new THREE.BufferGeometry();
        const particlePositions = new Float32Array(particleCount * 3);
        const particleScales = new Float32Array(particleCount);

        for (let i = 0; i < particleCount; i++) {
            particlePositions[i * 3] = (Math.random() - 0.5) * 6.0;
            particlePositions[i * 3 + 1] = Math.random() * 3.5;
            particlePositions[i * 3 + 2] = (Math.random() - 0.5) * 4.0;
            particleScales[i] = Math.random() * 0.8 + 0.2;
        }

        particleGeom.setAttribute('position', new THREE.BufferAttribute(particlePositions, 3));
        const particleMat = new THREE.PointsMaterial({
            color: 0x38bdf8,
            size: 0.028,
            transparent: true,
            opacity: 0.65,
            blending: THREE.AdditiveBlending,
        });
        const particleSystem = new THREE.Points(particleGeom, particleMat);
        scene.add(particleSystem);

        // --- SUBTLE MEDICAL GRID HORIZON ---
        const gridHelper = new THREE.GridHelper(10, 24, 0x0284c7, 0x0c213b);
        gridHelper.position.y = -0.42;
        gridHelper.material.transparent = true;
        gridHelper.material.opacity = 0.35;
        scene.add(gridHelper);

        // --- MOUSE PARALLAX & GAZE TRACKING ---
        let targetRotX = 0;
        let targetRotY = 0;
        let currentRotX = 0;
        let currentRotY = 0;

        const onPointerMove = (e) => {
            const nx = (e.clientX / window.innerWidth) * 2 - 1;
            const ny = -(e.clientY / window.innerHeight) * 2 + 1;
            // Angular limits for natural head gaze: ±18 deg yaw, ±12 deg pitch
            targetRotY = nx * 0.32;
            targetRotX = -ny * 0.20;
        };

        window.addEventListener('pointermove', onPointerMove, { passive: true });

        // --- ANIMATION LOOP ---
        const clock = new THREE.Clock();
        let animId = null;
        let isDisposed = false;
        const prefersReducedMotion = typeof window !== 'undefined'
            && typeof window.matchMedia === 'function'
            && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

        const renderFrame = () => {
            if (isDisposed) return;
            const elapsed = clock.getElapsedTime();

            // 1. Smooth Head Gaze Lerp
            currentRotX += (targetRotX - currentRotX) * 0.055;
            currentRotY += (targetRotY - currentRotY) * 0.055;
            headGroup.rotation.y = currentRotY;
            headGroup.rotation.x = currentRotX;

            // 2. Gentle Breathing (Torso & Head subtle rhythmic rise and chest expansion)
            const breath = Math.sin(elapsed * 1.3);
            torsoGroup.scale.y = 1.0 + breath * 0.015;
            torsoGroup.scale.z = 1.0 + breath * 0.022;
            headGroup.position.y = 1.05 + breath * 0.008;

            // 3. VR Visor Pulsing Glow
            const visorPulse = 2.4 + Math.sin(elapsed * 3.5) * 0.8;
            visorGlowMat.emissiveIntensity = visorPulse;
            visorGlowLight.intensity = 1.4 + Math.sin(elapsed * 3.5) * 0.4;
            beaconMesh.scale.setScalar(0.9 + Math.sin(elapsed * 5.0) * 0.2);

            // 4. Rotate 3D ECG Ribbon
            ecgMesh.rotation.y = elapsed * 0.12;
            ecgMesh.position.y = Math.sin(elapsed * 0.8) * 0.04;

            // 5. Floating Badge Buoyancy
            badge1.position.y = 1.62 + Math.sin(elapsed * 1.5 + 0.0) * 0.05;
            badge2.position.y = 1.55 + Math.sin(elapsed * 1.4 + 1.2) * 0.05;
            badge3.position.y = 0.72 + Math.sin(elapsed * 1.6 + 2.4) * 0.04;
            badge4.position.y = 0.78 + Math.sin(elapsed * 1.3 + 3.6) * 0.04;

            // 6. Drift Particles Upwards
            const posAttr = particleGeom.attributes.position;
            const positions = posAttr.array;
            for (let i = 0; i < particleCount; i++) {
                positions[i * 3 + 1] += 0.003;
                if (positions[i * 3 + 1] > 3.5) {
                    positions[i * 3 + 1] = 0.0;
                }
            }
            posAttr.needsUpdate = true;

            renderer.render(scene, camera);
        };

        const animate = () => {
            if (isDisposed || document.hidden || prefersReducedMotion) return;
            animId = requestAnimationFrame(animate);
            renderFrame();
        };

        if (prefersReducedMotion) {
            renderer.render(scene, camera);
        } else {
            animate();
        }

        const onVisibilityChange = () => {
            if (isDisposed || prefersReducedMotion) return;
            if (document.hidden) {
                if (animId !== null) {
                    cancelAnimationFrame(animId);
                    animId = null;
                }
            } else if (animId === null) {
                animate();
            }
        };
        document.addEventListener('visibilitychange', onVisibilityChange);

        // --- RESIZE HANDLER ---
        const onResize = () => {
            if (!container || isDisposed) return;
            width = container.clientWidth || window.innerWidth;
            height = container.clientHeight || window.innerHeight;
            camera.aspect = width / height;
            camera.updateProjectionMatrix();
            renderer.setSize(width, height);
            if (prefersReducedMotion) renderer.render(scene, camera);
        };

        window.addEventListener('resize', onResize);

        // --- CLEANUP ---
        return () => {
            isDisposed = true;
            if (animId !== null) cancelAnimationFrame(animId);
            document.removeEventListener('visibilitychange', onVisibilityChange);
            window.removeEventListener('pointermove', onPointerMove);
            window.removeEventListener('resize', onResize);
            scene.traverse((obj) => {
                if (obj.geometry && typeof obj.geometry.dispose === 'function') {
                    obj.geometry.dispose();
                }
                if (obj.material) {
                    const mats = Array.isArray(obj.material) ? obj.material : [obj.material];
                    mats.forEach((m) => {
                        if (m?.map && typeof m.map.dispose === 'function') m.map.dispose();
                        if (typeof m?.dispose === 'function') m.dispose();
                    });
                }
            });
            if (renderer.domElement && renderer.domElement.parentNode) {
                renderer.domElement.parentNode.removeChild(renderer.domElement);
            }
            renderer.dispose();
            scene.clear();
        };
    }, []);

    return (
        <div
            ref={mountRef}
            className={`medical-vr-background-container ${className}`}
            style={{
                position: 'fixed',
                top: 0,
                left: 0,
                width: '100vw',
                height: '100vh',
                overflow: 'hidden',
                zIndex: 0,
                pointerEvents: 'none',
                background: 'radial-gradient(ellipse at 50% 38%, #0f1d35 0%, #070e1b 60%, #020617 100%)',
            }}
            aria-hidden="true"
        />
    );
}
